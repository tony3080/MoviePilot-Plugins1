// Run with NODE_PATH pointing to the development Playwright installation.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'

const require = createRequire(import.meta.url)
const { chromium } = require('playwright')
const script = await readFile(new URL('../plugins.v2/zxforummonitor/extract.js', import.meta.url), 'utf8')
const extract = new Function(`return (${script})`)()
const browser = await chromium.launch({ channel: 'msedge', headless: true })
const page = await browser.newPage()
const options = {
  itemSelector: '.discuss-item',
  contentSelector: '.content',
  emptySelector: '.empty',
  maxItems: 2000,
}
const snapshot = () => page.evaluate(extract, options)

try {
  await page.setContent(`
    <section>
      <div class="discuss-item" data-discuss-id="2">
        <span class="author">Alice</span><time datetime="2026-11-09T12:00:00+08:00">今天</time>
        <h3>Second post</h3>
        <div class="content"><p>Hello &amp; world</p><p>第二行<br>第三行</p>
          <button>Reply</button><div class="replies">Do not forward replies</div>
        </div>
        <a href="https://pc.zx017.net/forum/discussDetail?id=2">Details</a>
        <a href="https://cdncos.aigupiao.com/files/download?id=lesson" data-file-url="https://cdncos.aigupiao.com/files/download?id=lesson" data-name="lesson.pdf" class="file_attachment">PDF</a>
      </div>
      <div class="discuss-item" data-discuss-id="1"><div class="content">First post</div></div>
      <div class="discuss-item" style="display:none" data-discuss-id="template"><div class="content">Template</div></div>
    </section>
  `)
  let result = await snapshot()
  assert.equal(result.items.length, 2)
  assert.equal(result.items[0].id, 'data-discuss-id:2')
  assert.equal(result.items[0].author, 'Alice')
  assert.equal(result.meta.url, 'about:')
  assert.equal(result.items[0].time, '2026-11-09T12:00:00+08:00')
  assert.ok(result.items[0].text.includes('Hello & world'))
  assert.ok(result.items[0].text.includes('第二行\n第三行'))
  assert.ok(!result.items[0].text.includes('Reply'))
  assert.ok(!result.items[0].text.includes('Do not forward'))
  assert.ok(!result.items[0].text.includes('Alice'))
  assert.deepEqual(result.items[0].documents, [{
    url: 'https://cdncos.aigupiao.com/files/download?id=lesson', name: 'lesson.pdf',
    is_pdf: true,
  }])
  await page.setContent(`
    <div class="discuss-item" data-discuss-id="100154">
      <time>2026-11-09 20:11</time>
      <div class="content">Research report</div>
      <div class="file_wrap"><div class="file_box">
        <div class="file_box_img pdf_img"></div>
        <div class="file_box_preview" data-type="pdf" data-name="AI短剧产业链深度分析报告.pdf"
          data-link="https://img1-cdn-picsh.stock-ring.com/download/pdf/2026-11-9/1794226228232.pdf">AI短剧产业链深度分析报告.pdf</div>
        <a class="file_box_download" href="javascript:void(0)" data-type="pdf"
          data-name="AI短剧产业链深度分析报告.pdf"
          data-link="https://img1-cdn-picsh.stock-ring.com/download/pdf/2026-11-9/1794226228232.pdf"></a>
      </div></div>
      <div class="replies"><a href="https://cdncos.aigupiao.com/reply.pdf">reply.pdf</a></div>
      <a class="file_box_download" href="javascript:void(0)" data-type="doc"
        data-name="report.doc" data-link="https://cdncos.aigupiao.com/report.doc"></a>
    </div>
  `)
  result = await snapshot()
  assert.equal(result.items[0].time, '2026-11-09 20:11')
  assert.deepEqual(result.items[0].documents, [{
    url: 'https://img1-cdn-picsh.stock-ring.com/download/pdf/2026-11-9/1794226228232.pdf',
    name: 'AI短剧产业链深度分析报告.pdf', is_pdf: true,
  }])

  await page.setContent('<input id="log_name"><input id="log_pwd"><div class="empty">No data</div>')
  assert.equal((await snapshot()).error, 'login')

  await page.setContent('<div class="empty">暂无消息</div>')
  result = await snapshot()
  assert.deepEqual(result.items, [])
  assert.equal(result.empty, true)

  await page.setContent('<div class="discuss-item" data-discuss-id="2"><div class="content">Loading</div></div>')
  assert.equal((await page.evaluate(extract, { ...options, itemSelector: '[' })).error, 'selector')
  assert.equal((await page.evaluate(extract, { ...options, maxItems: 0 })).error, 'overflow')

  await page.setContent('<div class="discuss-item" data-discuss-id="3"><div class="content"></div></div>')
  assert.equal((await snapshot()).error, 'incomplete')

  // Exercise the wait for an asynchronously loaded message rather than baselining
  // the initial empty shell.
  await page.setContent('<main></main>')
  await page.evaluate(() => {
    setTimeout(() => {
      document.querySelector('main').innerHTML =
        '<div class="discuss-item" data-discuss-id="4"><div class="content">Arrived later</div></div>'
    }, 150)
  })
  result = await snapshot()
  assert.equal(result.items[0].text, 'Arrived later')

  await page.setContent(`
    <ul class="live_detail_list">
      <li class="li_detail_cont_12345">
        <div class="single_detail_check" data-id="12345" style="display:none"></div>
        <div class="detail_cont_mid">
          <div class="teacher_title"><h4>Forum author</h4></div>
          <img class="avatar" src="https://cdncos.aigupiao.com/avatar.jpg">
          <span class="recTime">2026-11-09 14:30</span>
          <div id="o_cont_12345">
            <div class="jx_cont_short">Short preview...</div>
            <div class="jx_cont_lang" style="display:none"><p>Complete message</p><p>Second paragraph</p></div>
          </div>
          <div class="detail_img_wrap">
            <a href="https://cdncos.aigupiao.com/original.jpg"><img src="https://cdncos.aigupiao.com/thumb.jpg"></a>
            <a style="display:none" href="https://cdncos.aigupiao.com/second.jpg"><img src="https://cdncos.aigupiao.com/second.jpg"></a>
          </div>
          <div class="sup_box" data-forum_id="99" data-article_id="12345">Like 17</div>
          <ul class="goods_comment_list"><li>Unrelated comment
            <div class="detail_img_wrap"><a href="https://cdncos.aigupiao.com/comment.jpg"><img src="https://cdncos.aigupiao.com/comment.jpg"></a></div>
          </li></ul>
        </div>
      </li>
    </ul>
  `)
  result = await page.evaluate(extract, {
    ...options, itemSelector: '.live_detail_list > li[class*="li_detail_cont_"]', contentSelector: '',
  })
  assert.equal(result.items.length, 1)
  assert.equal(result.items[0].id, 'zxpost:99:12345')
  assert.equal(result.items[0].author, 'Forum author')
  assert.ok(result.items[0].text.includes('Complete message'))
  assert.ok(!result.items[0].text.includes('Short preview'))
  assert.ok(!result.items[0].text.includes('Unrelated comment'))
  assert.deepEqual(result.items[0].images, [
    'https://cdncos.aigupiao.com/original.jpg', 'https://cdncos.aigupiao.com/second.jpg',
  ])
  const selectScript = await readFile(new URL('../plugins.v2/zxforummonitor/select_circle.js', import.meta.url), 'utf8')
  // Use a real origin so localStorage works, with all requests intercepted locally.
  await page.route('https://pc.zx017.net/**', route => route.fulfill({
    contentType: 'text/html', body: '<!-- <select><option value="283+1+0+join">实战教学</option></select> -->',
  }))
  await page.goto('https://pc.zx017.net/forum/publishDiscuss')
  await page.evaluate(() => {
    window.forum_select_join = [{ id: 283, name: '实战教学' }]
    window.ListId = '171'
    window.circleInfo = { id: 171, name: 'V专栏' }
    window.changeFn = value => { window.ListId = value.split('+')[0] }
  })
  const selected = await page.evaluate(new Function(`return (${selectScript})`)(), { circleName: '实战教学' })
  assert.equal(selected.circleId, '283')
  assert.equal(selected.switching, true)
  assert.equal(selected.reload, false)
  assert.equal(await page.evaluate(() => window.ListId), '283')
  assert.equal(await page.evaluate(() => localStorage.publish_forun_select), '283+1+0+join')
  assert.equal((await page.evaluate(new Function(`return (${selectScript})`)(), { circleName: 'missing' })).error, 'circle')
  await page.setContent(`<ul class="live_detail_list"><li class="li_detail_cont_1">
    <div class="jx_cont_lang">Old circle</div><div class="sup_box" data-forum_id="171"></div>
  </li></ul>`)
  await page.evaluate(() => {
    window.ListId = '283'
    window.circleInfo = { id: 283, name: '实战教学' }
    setTimeout(() => {
      document.querySelector('.jx_cont_lang').textContent = 'Requested circle'
      document.querySelector('.sup_box').setAttribute('data-forum_id', '283')
    }, 150)
  })
  result = await page.evaluate(extract, {
    ...options, itemSelector: '.live_detail_list > li', contentSelector: '',
    circleId: '283', circleName: '实战教学',
  })
  assert.equal(result.items[0].text, 'Requested circle')
  assert.equal(result.items[0].id, 'zxpost:283:1')

  await page.setContent('<textarea>Publish editor</textarea>')
  assert.equal((await snapshot()).error, 'unrecognized')
  console.log('PASS: browser extraction, login, hidden templates, empty states, loading, selectors and editor rejection')
} finally {
  await browser.close()
}
