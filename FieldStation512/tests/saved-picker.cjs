// Exercise the local picker without an enrolled machine or real launch.
const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

async function test() {
  const browser = await chromium.launch({executablePath: process.env.CHROME || '/usr/bin/google-chrome',
    args: ['--disable-background-networking', '--disable-sync', '--no-first-run']})
  try {
    const page = await browser.newPage()
    page.setDefaultTimeout(4500)
    const html = fs.readFileSync(path.join(__dirname, '../live/picker/app/ui.html'), 'utf8')
    const state = {host:{available_mib:16000,total_mib:32000,max_ram_mib:12000,reserve_mib:4000,cpu_threads:8},
      running:false,ready:true,live_ready:true,hardware_accelerated:true,desktop_available:true}
    const posts = [], errors = []
    page.on('pageerror', err => errors.push(err.message))
    await page.route('**/*', route => {
      const request = route.request()
      const u = new URL(request.url())
      if (u.origin !== 'http://picker.invalid') return route.abort()
      if (u.pathname === '/') return route.fulfill({contentType:'text/html',body:html})
      if (request.method() === 'POST') posts.push([u.pathname,request.postDataJSON()])
      return route.fulfill({json:u.pathname === '/state' ? state : {}})
    })
    await page.goto('http://picker.invalid/')
    for (const kind of ['live', 'ubuntu']) {
      const start = kind === 'live' ? '/start-live' : '/start'
      await page.click('#tune-'+kind)
      assert.equal(await page.isChecked('#edge'), false)
      if (kind === 'live') await page.check('#network')
      await page.check('#edge')
      assert.equal(await page.isChecked('#network'), false)
      assert.equal(await page.isDisabled('#network'), true)
      await page.click('#start')
      await page.waitForSelector('#tune',{state:'hidden'})
      const [action,body] = posts.at(-1)
      assert.equal(action,start)
      assert.equal(body.edge,true)
      assert.equal(body.network,false)
      await page.click('#tune-'+kind)
      assert.equal(await page.isChecked('#edge'),false)
      await page.click('#cancel')
      await page.click('#'+kind)
      await page.waitForFunction(k => !document.getElementById(k).disabled,kind)
      assert.equal(posts.at(-1)[0],start)
      assert.equal(!!posts.at(-1)[1].edge,false)
      assert.equal(posts.at(-1)[1].network,false)
    }
    assert.equal(posts.length,4)
    state.live_access=true
    await page.waitForFunction(()=>document.getElementById('live-link').textContent.includes('NAT'))
    await page.click('#live')
    await page.waitForFunction(()=>!document.getElementById('live').disabled)
    assert.equal(posts.at(-1)[1].network,true)
    await page.click('#tune-live')
    assert.equal(await page.isChecked('#network'),false)
    await page.click('#start')
    await page.waitForSelector('#tune',{state:'hidden'})
    assert.equal(posts.at(-1)[1].network,false)
    assert.deepEqual(errors,[])
    console.log('PASS both saved guests, explicit wired DHCP, exclusion of NAT, single-boot reset and quick starts')
  } finally { await browser.close() }
}
test().catch(err=>{console.error(err);process.exitCode=1})
