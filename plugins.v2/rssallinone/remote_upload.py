"""CD2 upload worker with bounded instant probes and persistent fallback policy."""

from __future__ import annotations

import hashlib
import queue
import threading
import time
import uuid
from pathlib import Path
from pathlib import PurePosixPath

from .cd2_wire import Client, MESSAGES as msg


RESPONSE_IDLE_TIMEOUT = 60


class UploadError(RuntimeError):
    pass


class RetryableUploadError(UploadError):
    retry_safe = False


class UploadIdleTimeout(RetryableUploadError):
    pass


class UploadCleanupError(UploadError):
    pass


class CloudConflict(UploadError):
    pass


class NotInstant(UploadError):
    def __init__(self, message, sha1=""):
        super().__init__(message)
        self.sha1 = sha1


def describe_error(error, token=""):
    text = str(error).strip() or type(error).__name__
    return text.replace(token, "[REDACTED]") if token else text


def identity(path):
    item = Path(path).resolve(strict=True)
    stat = item.stat()
    if not item.is_file() or stat.st_size <= 0:
        raise UploadError("目标必须是非空文件")
    return {
        "path": str(item), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns,
        "ctime_ns": stat.st_ctime_ns, "device": stat.st_dev, "inode": stat.st_ino,
    }


def sha1_file(item, stop=None):
    digest = hashlib.sha1()
    with open(item["path"], "rb") as stream:
        while True:
            if stop is not None and stop.is_set():
                raise UploadError("上传任务已停止")
            data = stream.read(4 * 1024 * 1024)
            if not data:
                break
            digest.update(data)
    if identity(item["path"]) != item:
        raise UploadError("计算 SHA1 期间文件发生变化")
    return digest.hexdigest()


def verify_existing(client, destination, size, sha1, metadata, stop, *, missing_ok=False):
    target = PurePosixPath(destination)
    listing = None
    match = None
    try:
        listing = client.GetSubFiles(
            msg["ListRequest"](path=str(target.parent), forceRefresh=True),
            metadata=metadata, timeout=30,
        )
        # Consume every page so a later listing error cannot look like success.
        for page in listing:
            if stop.is_set():
                raise UploadError("上传任务已停止")
            for entry in page.subFiles:
                if entry.fullPathName != destination:
                    continue
                if match is not None:
                    raise CloudConflict("云端目标路径返回多条记录，需要人工核查")
                match = entry
    except Exception as error:
        import grpc
        if missing_ok and isinstance(error, grpc.RpcError) and error.code() == grpc.StatusCode.NOT_FOUND:
            return None
        raise
    finally:
        if hasattr(listing, "cancel"):
            listing.cancel()
    if match is None:
        if missing_ok:
            return None
        raise UploadError("CD2 跳过了上传，但刷新目录后未找到云端目标文件")
    if match.isDirectory or match.isLocal or match.fileType != 1:
        raise CloudConflict("云端目标不是预期的云端文件，需要人工核查")
    if match.size != size:
        raise CloudConflict(f"云端同路径文件大小不一致：本地={size}，云端={match.size}")
    cloud_sha1 = match.fileHashes.get(2, "").strip()
    if cloud_sha1 and cloud_sha1.lower() != sha1.lower():
        raise CloudConflict("云端同路径文件 SHA1 不一致，需要人工核查")
    return {
        "cloud_path": destination, "cloud_size": match.size,
        "cloud_sha1": cloud_sha1, "verification": "sha1" if cloud_sha1 else "size",
    }


def is_transient_error(error):
    import grpc
    if isinstance(error, RetryableUploadError):
        return True
    if isinstance(error, grpc.RpcError):
        return error.code() in {
            grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED,
            grpc.StatusCode.CANCELLED,
        }
    text = str(error).casefold()
    return isinstance(error, UploadError) and any(word in text for word in (
        "error sending request", "dns error", "connection reset",
        "connection refused", "timed out", "回调通道提前结束",
    ))


def confirm_session_cleanup(client, destination, metadata):
    """A cancelled RPC is not enough if the corresponding remote task remains."""
    for page in range(1, 101):
        reply = client.GetUploadFileList(
            msg["UploadListRequest"](
                getAll=True, itemsPerPage=500, pageNumber=page,
                operatorTypeFilter=3,
            ), metadata=metadata, timeout=15,
        )
        rows = list(reply.uploadFiles)
        for row in rows:
            if (
                row.destPath == destination and row.operatorType == 3
                and row.statusEnum not in (2, 5, 6, 8)
            ):
                return False
        if len(rows) < 500:
            return True
    raise UploadCleanupError("无法完整核对 CD2 上传任务列表")


class SharedUploadChannel:
    """One callback stream per serial batch; every file keeps its own session."""

    def __init__(self, config, stop=None, emit=None):
        self.config = dict(config)
        self.stop = stop or threading.Event()
        self.log = emit or (lambda _text: None)
        self.token = str(config.get("token") or "").strip()
        self.metadata = (("authorization", "Bearer " + self.token),)
        self.session_lock = threading.Lock()
        self.channel = self.client = self.stream = self.receiver = None
        self.events = None
        self.receiver_started = threading.Event()
        self.closed = threading.Event()
        self.ended = threading.Event()
        self.started_at = 0.0
        self.channel_id = ""
        self.open_count = 0

    def open(self):
        import grpc
        if self.stream is not None and not self.ended.is_set():
            self.log(f"复用 CD2 回调通道：通道={self.channel_id}")
            return
        self.close()
        self.channel_id = uuid.uuid4().hex[:12]
        self.channel = grpc.insecure_channel(self.config["address"])
        self.client = Client(self.channel)
        info = self.client.GetSystemInfo(msg["Empty"](), metadata=self.metadata, timeout=15)
        if not info.IsLogin or not info.SystemReady:
            raise UploadError("CD2 尚未登录或未就绪")
        events = self.events = queue.Queue(maxsize=256)
        closed = self.closed = threading.Event()
        ended = self.ended = threading.Event()
        started = self.receiver_started = threading.Event()
        channel_id = self.channel_id
        self.started_at = time.monotonic()
        stream = self.stream = self.client.RemoteUploadChannel(
            msg["ChannelRequest"](device_id="mp-cd2-media-" + channel_id),
            metadata=self.metadata,
            timeout=max(86400, int(self.config.get("full_upload_timeout") or 86400)) + 60,
        )
        self.open_count += 1
        self.log(f"CD2 回调通道调用已创建：通道={channel_id}，本批次第 {self.open_count} 次建立")

        def enqueue(kind, event):
            while not closed.is_set():
                try:
                    events.put((kind, event), timeout=0.2)
                    return
                except queue.Full:
                    continue

        def receive():
            started.set()
            self.log(f"CD2 回调通道接收线程已开始读取：通道={channel_id}")
            try:
                for event in stream:
                    if closed.is_set():
                        break
                    enqueue("event", event)
            except Exception as error:
                if not closed.is_set():
                    self.log(
                        f"CD2 回调通道异常结束：通道={channel_id}，"
                        + describe_error(error, self.token)
                    )
                    enqueue("error", error)
            finally:
                ended.set()
                enqueue("end", None)

        self.receiver = threading.Thread(target=receive, daemon=True, name="cd2-media-events")
        self.receiver.start()
        # This confirms only local consumption, not server-side registration.
        if not started.wait(timeout=5):
            self.log(f"CD2 接收线程尚未确认启动：通道={channel_id}")
        self.log(f"CD2 回调通道本地接收已启动，准备创建会话：通道={channel_id}")

    def cancel_session(self, upload_id, destination):
        import grpc
        try:
            self.client.RemoteUploadControl(
                msg["ControlRequest"](upload_id=upload_id, cancel={}),
                metadata=self.metadata, timeout=15,
            )
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.NOT_FOUND:
                raise
        self.log(f"已发送 CD2 会话取消请求：会话={upload_id}")
        for delay in (0, 0.2, 0.5, 1.0):
            if delay and self.stop.wait(delay):
                break
            if confirm_session_cleanup(self.client, destination, self.metadata):
                self.log(f"已确认 CD2 旧任务结束：会话={upload_id}")
                return
        raise UploadCleanupError(f"CD2 旧任务尚未结束，停止创建替代任务：会话={upload_id}")

    def close(self):
        self.closed.set()
        for resource, method in ((self.stream, "cancel"), (self.channel, "close")):
            if resource is not None:
                try:
                    getattr(resource, method)()
                except Exception as error:
                    self.log("关闭 CD2 回调通道时发生异常：" + describe_error(error, self.token))
        if self.receiver is not None:
            self.receiver.join(timeout=1)
        if self.stream is not None:
            self.log(f"CD2 回调通道已关闭：通道={self.channel_id}")
        self.channel = self.client = self.stream = self.receiver = None


def upload_once(config, item, stop=None, emit=None, on_hash=None,
                allow_full_upload=False, on_noninstant=None, connection=None,
                verify_before_upload=False, on_session=None):
    shared = connection or SharedUploadChannel(config, stop, emit)
    try:
        with shared.session_lock:
            return _upload_once(
                config, item, stop, emit, on_hash, allow_full_upload, on_noninstant,
                shared, verify_before_upload, on_session,
            )
    finally:
        if connection is None:
            shared.close()


def _upload_once(config, item, stop, emit, on_hash, allow_full_upload,
                 on_noninstant, shared, verify_before_upload, on_session):
    log = emit or (lambda text: None)
    stop = stop or threading.Event()
    address, token = str(config.get("address") or "").strip(), str(config.get("token") or "").strip()
    if not address or not token or "://" in address:
        raise UploadError("CD2 gRPC 地址或令牌未配置")
    max_request = max(128 * 1024, min(16 * 1024 * 1024, int(config.get("max_request_bytes") or 4 * 1024 * 1024)))
    max_probe = max(max_request, min(64 * 1024 * 1024, int(config.get("max_probe_bytes") or 16 * 1024 * 1024)))
    probe_timeout = max(60, min(7200, int(config.get("attempt_timeout") or 1800)))
    full_timeout = max(60, min(604800, int(config.get("full_upload_timeout") or 86400)))
    full_upload = bool(allow_full_upload)
    deadline = time.monotonic() + (full_timeout if full_upload else probe_timeout)
    metadata = (("authorization", "Bearer " + token),)
    upload_id = ""
    start_attempted = False
    finished = False
    sent = 0
    transferred = False
    expected = {
        key: item[key]
        for key in ("path", "size", "mtime_ns", "ctime_ns", "device", "inode")
        if key in item
    }
    ignored_events = 0
    valid_callback_seen = False
    failure = None
    try:
        try:
            cache_sha1 = str(item.get("sha1") or "").strip()
            if identity(expected["path"]) != expected:
                raise UploadError("开始上传前媒体文件已变化")
            if len(cache_sha1) != 40 or any(char not in "0123456789abcdefABCDEF" for char in cache_sha1):
                log("开始计算本地 SHA1：文件=" + expected["path"])
                cache_sha1 = sha1_file(expected, stop)
                item["sha1"] = cache_sha1
                if on_hash is not None:
                    on_hash(cache_sha1)
                    log("SHA1 已计算并保存到数据库：" + cache_sha1)
                else:
                    log("已计算本地 SHA1：" + cache_sha1)
            else:
                log("复用已保存 SHA1，无需重新计算：" + cache_sha1)
        except FileNotFoundError as error:
            raise UploadError("媒体文件已不存在") from error
        if stop.is_set():
            raise UploadError("上传任务已停止")
        if time.monotonic() >= deadline:
            raise UploadError("上传尝试超时")
        destination = str(item["destination"])
        shared.open()
        client, events = shared.client, shared.events
        if verify_before_upload:
            if not confirm_session_cleanup(client, destination, metadata):
                raise UploadCleanupError("CD2 同目标旧任务仍存在，暂不重试")
            verification = verify_existing(
                client, destination, item["size"], cache_sha1, metadata, stop, missing_ok=True,
            )
            if verification:
                if identity(expected["path"]) != expected:
                    raise UploadError("核对云端文件时本地媒体文件已变化")
                finished = True
                log("重试前云端目标已存在且核对通过，无需再次上传：" + destination)
                return {
                    "status": "completed", "sent_bytes": 0, "sha1": cache_sha1,
                    "result": "already_exists", **verification,
                }
        if on_session is not None:
            on_session("", destination)
        start_attempted = True
        session_started_at = time.monotonic()
        started = client.StartRemoteUpload(
            msg["StartRequest"](
                file_path=destination, file_size=item["size"],
                known_hashes={2: cache_sha1}, client_can_calculate_hashes=True,
            ), metadata=metadata, timeout=30,
        )
        upload_id = started.upload_id
        if not upload_id:
            raise UploadError("CD2 没有返回 upload_id")
        if on_session is not None:
            on_session(upload_id, destination)
        log(
            f"CD2 上传会话开始：会话={upload_id}，目标={destination}，已提交 SHA1，"
            f"回调通道={shared.channel_id}"
        )
        if full_upload:
            log("本次会话优先秒传，无法秒传时允许正常上传：" + destination)
        previous_status = None
        progress_at = time.monotonic()
        response_at = progress_at
        received_response = False
        while True:
            if stop.is_set():
                raise UploadError("上传任务已停止")
            now = time.monotonic()
            idle_remaining = RESPONSE_IDLE_TIMEOUT - (now - response_at)
            if idle_remaining <= 0:
                context = (
                    f"最后状态={previous_status}" if received_response
                    else "尚未收到本会话的有效响应"
                )
                message = (
                    f"CD2 连续 {RESPONSE_IDLE_TIMEOUT} 秒无有效响应："
                    f"会话={upload_id}，{context}"
                )
                log(message)
                raise UploadIdleTimeout(message)
            if now >= deadline:
                raise UploadError("上传尝试超时")
            try:
                kind, event = events.get(
                    timeout=min(0.5, idle_remaining, max(0.001, deadline - now))
                )
            except queue.Empty:
                continue
            if kind == "error":
                raise event
            if kind == "end":
                raise UploadError("CD2 回调通道提前结束")
            if event.upload_id != upload_id:
                ignored_events += 1
                if ignored_events <= 5:
                    log(
                        f"CD2 收到其他会话回调：当前会话={upload_id}，"
                        f"回调会话={event.upload_id or '<空>'}"
                    )
                continue
            event_kind = event.WhichOneof("request")
            if not valid_callback_seen:
                elapsed = (
                    time.monotonic() - shared.started_at
                )
                log(
                    f"CD2 收到本会话首个回调：会话={upload_id}，"
                    f"类型={event_kind or '<空>'}，"
                    f"会话创建后={time.monotonic() - session_started_at:.3f} 秒，"
                    f"通道启动后={elapsed:.3f} 秒"
                )
                valid_callback_seen = True
            if event_kind == "hash_data":
                request = event.hash_data
                if request.hash_type != 2:
                    raise UploadError(f"CD2 请求了不支持的哈希类型：{request.hash_type}")
                client.RemoteHashProgress(
                    msg["HashProgress"](
                        upload_id=upload_id, bytes_hashed=item["size"],
                        total_bytes=item["size"], hash_type=2, hash_value=cache_sha1,
                    ),
                    metadata=metadata, timeout=20,
                )
            elif event_kind == "read_data":
                request = event.read_data
                length = int(request.length)
                if length <= 0 or int(request.offset) < 0 or int(request.offset) + length > item["size"]:
                    raise UploadError("CD2 请求的读取范围无效")
                if not full_upload and (length > max_request or sent + length > max_probe):
                    raise UploadError(
                        f"CD2 请求读取 {length} 字节，超过本次秒传探测上限；"
                        "尚未收到实际传输状态，不计入非秒传次数"
                    )
                offset = int(request.offset)
                remaining = length
                with open(expected["path"], "rb") as stream_file:
                    stream_file.seek(offset)
                    while remaining:
                        if stop.is_set():
                            raise UploadError("上传任务已停止")
                        if time.monotonic() >= deadline:
                            raise UploadError("上传尝试超时")
                        if identity(expected["path"]) != expected:
                            raise UploadError("发送文件数据前发现媒体文件已变化")
                        chunk_size = min(remaining, max_request, 1024 * 1024)
                        payload = stream_file.read(chunk_size)
                        if len(payload) != chunk_size or identity(expected["path"]) != expected:
                            raise UploadError("读取文件数据时媒体文件发生变化")
                        reply = client.RemoteReadData(
                            msg["ReadUpload"](
                                upload_id=upload_id, offset=offset, length=chunk_size,
                                lazy_read=request.lazy_read, data=payload,
                                is_last_chunk=remaining == chunk_size,
                            ),
                            metadata=metadata, timeout=20,
                        )
                        if not reply.success or reply.bytes_received != chunk_size:
                            detail = describe_error(reply.error_message, token) if reply.error_message else ""
                            raise UploadError("CD2 未确认接收完整文件数据：" + detail)
                        sent += chunk_size
                        offset += chunk_size
                        remaining -= chunk_size
                        if full_upload and time.monotonic() - progress_at >= 10:
                            progress_at = time.monotonic()
                            log(f"正常上传进度：目标={destination}，本会话累计确认发送={sent} 字节")
                if not full_upload:
                    log(f"已发送校验片段：偏移={request.offset}，长度={length}")
            elif event_kind == "status_changed":
                status = event.status_changed
                if status.status != previous_status:
                    previous_status = status.status
                    detail = describe_error(status.error_message, token) if status.error_message else ""
                    log(f"CD2 会话状态：会话={upload_id}，状态={status.status}，说明={detail}")
                if status.status == 5:
                    if identity(expected["path"]) != expected:
                        raise UploadError("CD2 返回完成时媒体文件已变化")
                    finished = True
                    return {
                        "status": "completed", "sent_bytes": sent, "sha1": cache_sha1,
                        "result": "uploaded" if transferred else "instant",
                    }
                if status.status == 6:
                    finished = True
                    verification = verify_existing(
                        client, destination, item["size"], cache_sha1, metadata, stop,
                    )
                    if identity(expected["path"]) != expected:
                        raise UploadError("核对云端文件时本地媒体文件已变化")
                    basis = "路径、大小和 SHA1" if verification["verification"] == "sha1" else "路径和大小（云端未提供 SHA1）"
                    log(f"云端目标已存在，核对通过：目标={destination}，依据={basis}")
                    return {
                        "status": "completed", "sent_bytes": sent, "sha1": cache_sha1,
                        "result": "already_exists", **verification,
                    }
                if status.status == 3:
                    if not full_upload:
                        if on_noninstant is None or not on_noninstant():
                            raise NotInstant("CD2 已进入真实传输，本次入库回退", cache_sha1)
                        full_upload = True
                        deadline = time.monotonic() + full_timeout
                        log("累计 3 次非秒传，当前会话转为正常上传：" + destination)
                    elif not transferred:
                        log("CD2 未能秒传，当前会话继续正常上传：" + destination)
                    transferred = True
                if status.status in (2, 8, 9, 10):
                    raise UploadError(
                        f"CD2 上传失败：状态={status.status}"
                        + (f"，原因={describe_error(status.error_message, token)}" if status.error_message else "")
                    )
            else:
                continue
            # Start the next wait after local reads and request replies have finished.
            received_response = True
            response_at = time.monotonic()
    except Exception as error:
        if is_transient_error(error) and not stop.is_set():
            failure = error if isinstance(error, RetryableUploadError) else RetryableUploadError(
                describe_error(error, token)
            )
        else:
            failure = error
        failure.start_attempted = start_attempted
        failure.upload_id = upload_id
        if finished:
            failure.cleanup_confirmed = True
        raise failure
    finally:
        if ignored_events > 5:
            log(f"CD2 其他会话回调已忽略：数量={ignored_events}，当前会话={upload_id or '<未创建>'}")
        if upload_id and not finished:
            try:
                shared.cancel_session(upload_id, str(item["destination"]))
                if failure is not None:
                    failure.cleanup_confirmed = True
            except Exception as error:
                log(f"取消 CD2 会话失败：会话={upload_id}，原因={describe_error(error, token)}")
                shared.close()
                raise UploadCleanupError(
                    f"CD2 旧会话清理未确认，停止重试：会话={upload_id}，"
                    f"原错误={describe_error(failure or error, token)}"
                ) from error
        if failure is not None:
            if isinstance(failure, RetryableUploadError):
                failure.retry_safe = bool(
                    getattr(failure, "cleanup_confirmed", False) or not start_attempted
                )
            shared.close()
