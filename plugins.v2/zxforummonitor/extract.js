async ({itemSelector, contentSelector, emptySelector, maxItems, circleId, circleName}) => {
    const meta = () => ({
        url: location.protocol === 'https:' ? location.origin + location.pathname : location.protocol,
        title: (document.title || '').trim().slice(0, 120),
        loginForm: !!document.querySelector('#log_name, #log_pwd, .login_wx_wrap'),
        itemCount: document.querySelectorAll(itemSelector || '').length,
        signedIn: typeof window.user_id !== 'undefined' && Number(window.user_id) > 0,
        circleId: String(window.ListId || ''),
        circleName: String(window.circleInfo && window.circleInfo.name || ''),
    });
    const login = () => /\/(?:login|register)(?:\/|$)/i.test(location.pathname)
        || !!document.querySelector('#log_name, #log_pwd, .login_wx_wrap');
    const visible = node => !!node.getClientRects().length;
    const query = (node, selector) => selector ? node.querySelector(selector) : null;
    const text = node => node ? (node.innerText || node.textContent || '').trim() : '';
    const attribute = (node, names) => {
        for (const name of names) {
            const value = node.getAttribute(name);
            if (value) return `${name}:${value}`;
        }
        return '';
    };
    try {
        // Fail closed on login, loading, editor, or changed markup.
        const deadline = Date.now() + 15000;
        let nodes = [];
        let empty = false;
        do {
            if (login()) return {error: 'login', meta: meta()};
            if (circleId && (
                String(window.ListId) !== circleId
                || String(window.circleInfo && window.circleInfo.id) !== circleId
                || String(window.circleInfo && window.circleInfo.name).trim() !== circleName
            )) {
                await new Promise(resolve => setTimeout(resolve, 300));
                continue;
            }
            nodes = [...document.querySelectorAll(itemSelector)].filter(visible);
            if (circleId && nodes.some(node =>
                query(node, '.sup_box[data-forum_id]')?.getAttribute('data-forum_id') !== circleId
            )) {
                nodes = [];
                await new Promise(resolve => setTimeout(resolve, 300));
                continue;
            }
            empty = emptySelector && [...document.querySelectorAll(emptySelector)].some(visible);
            if (nodes.length || empty) break;
            await new Promise(resolve => setTimeout(resolve, 500));
        } while (Date.now() < deadline);
        if (!nodes.length) {
            if (circleId && String(window.circleInfo && window.circleInfo.id) !== circleId)
                return {error: 'circle', meta: meta()};
            return empty
                ? {items: [], empty: true, meta: meta()}
                : {error: 'unrecognized', meta: meta()};
        }
        if (nodes.length > maxItems) return {error: 'overflow', meta: meta()};
        const items = nodes.map(node => {
            const siteId = (node.className || '').match(/(?:^|\s)li_detail_cont_(\d+)(?:\s|$)/);
            const siteForum = query(node, '.sup_box[data-forum_id]');
            const siteBody = siteId && (
                query(node, '.jx_cont_lang') || query(node, '.jx_cont_short')
                || query(node, '.charge_biref_x') || query(node, '[id^="o_cont_"]')
            );
            const body = contentSelector ? query(node, contentSelector)
                : siteBody || query(node, '.discuss_content, .discuss-content, .content, .text, .body') || node;
            const anchor = node.matches('a[href]') ? node
                : query(node, 'a[data-permalink], a.permalink, a[href*="discussDetail"], a[href*="discuss/detail"], a[href*="/article/"], a[href*="articleDetail"], a[href*="topicDetail"]');
            const clean = body ? body.cloneNode(true) : null;
            if (clean) {
                clean.querySelectorAll('script, style, button, input, textarea, .actions, .toolbar, .reply-list, .replies').forEach(child => child.remove());
                clean.querySelectorAll('br').forEach(child => child.replaceWith('\n'));
                clean.querySelectorAll('p, div, li').forEach(child => child.append('\n'));
            }
            const time = query(node, 'time, .publish-time, .publish_time, .create-time, .time, .recTime');
            const excluded = '.goods_comment_list, .reply-list, .replies, .teacher_title, .com_sup_box';
            const pictures = [...node.querySelectorAll('.detail_img_wrap a[href]')]
                .filter(anchor => !anchor.closest(excluded))
                .map(anchor => anchor.href);
            const files = new Map();
            node.querySelectorAll(
                'a[href], [data-url], [data-href], [data-file-url], [data-link], '
                + 'iframe[src], embed[src], object[data]'
            ).forEach(element => {
                if (element.closest(excluded)) return;
                const name = (element.getAttribute('download') || element.getAttribute('data-name')
                    || element.textContent || '').trim();
                const raw = element.getAttribute('data-link') || element.getAttribute('data-file-url')
                    || element.getAttribute('data-url') || element.getAttribute('data-href')
                    || element.getAttribute('href') || element.getAttribute('src')
                    || element.getAttribute('data') || '';
                let url;
                try { url = new URL(raw, location.href); } catch (_) { return; }
                if (!/^https?:$/.test(url.protocol)) return;
                const isPdf = element.getAttribute('data-type')?.toLowerCase() === 'pdf'
                    || /\.pdf$/i.test(name) || /\.pdf(?:[?#]|$)/i.test(url.href);
                if (isPdf) files.set(url.href, {url: url.href, name, is_pdf: true});
            });
            const documents = [...files.values()];
            if (clean) clean.querySelectorAll('img').forEach(img => {
                if (!img.closest(excluded))
                    pictures.push(img.getAttribute('data-original') || img.getAttribute('data-src') || img.src);
            });
            return {
                id: siteId ? `zxpost:${siteForum ? siteForum.getAttribute('data-forum_id') : ''}:${siteId[1]}`
                    : attribute(node, ['data-discuss-id', 'data-discuss_id', 'data-topic-id', 'data-id', 'data-article-id']),
                title: text(query(node, 'h1, h2, h3, .title, .charge_title')),
                text: clean ? (clean.textContent || '').trim() : '',
                author: text(query(node, '.author, .username, .user-name, .user_name, .teacher_title h4')),
                time: time ? time.getAttribute('datetime') || text(time) : '',
                link: siteId && siteForum
                    ? `${location.origin}/forum/publishDiscuss?_forum_id=${siteForum.getAttribute('data-forum_id')}&_msg_id=${siteId[1]}`
                    : anchor ? anchor.href : '',
                images: [...new Set(pictures.filter(Boolean))],
                documents,
            };
        });
        if (items.some(item => !item.text && !item.title && !item.images.length && !item.documents.length))
            return {error: 'incomplete', meta: meta()};
        return {items, meta: {
            ...meta(),
            imageCount: items.reduce((count, item) => count + item.images.length, 0),
            documentCount: items.reduce((count, item) => count + item.documents.length, 0),
            imageHosts: [...new Set(items.flatMap(item => item.images).map(value => {
                try { return new URL(value).hostname; } catch (_) { return 'invalid'; }
            }))],
        }};
    } catch (_) {
        return {error: 'selector'};
    }
}
