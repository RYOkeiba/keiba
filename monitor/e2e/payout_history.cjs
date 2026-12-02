// Long-term payout history: source totals and actual browser behavior.
const assert = require("node:assert/strict");
const { chromium } = require("playwright");
const data = require("../public/payout-f-history.json");
const sum = rows => {
  const invest=rows.reduce((s,r)=>s+r.invest,0), returned=rows.reduce((s,r)=>s+r.return,0);
  return {races:rows.length,invest,return:returned,pnl:returned-invest,roi:Math.round(returned/invest*1000)/10};
};
const yen=n=>(n<0?"-":"")+"¥"+Math.abs(n).toLocaleString("ja-JP");
const signed=n=>(n>0?"+":"")+yen(n);
(async()=>{
  assert.equal(data.races.length,886);
  for(const r of data.races)assert.equal(r.pnl,r.return-r.invest);
  assert.deepEqual(sum(data.races),data.total);
  for(const {year,...y} of data.years)assert.deepEqual(sum(data.races.filter(r=>r.date.startsWith(String(year)))),y);
  assert.deepEqual(data.total,{races:886,invest:8860000,return:7026331,pnl:-1833669,roi:79.3});
  const browser=await chromium.launch();
  try {
    for(const width of [390,1280]){
      const page=await browser.newPage({viewport:{width,height:900}});
      const errors=[];page.on("pageerror",e=>errors.push(String(e)));
      await page.goto(process.env.MONITOR_URL||"http://localhost:4173/");
      await page.locator("nav button").filter({hasText:"収支"}).click();
      await page.getByRole("button",{name:"長期シミュレーション",exact:true}).click();
      const table=page.getByTestId("payout-year-table");await table.waitFor();
      const lastDate=data.races.map(r=>r.date).sort().at(-1);
      assert.match(await page.getByTestId("payout-history").innerText(), new RegExp(lastDate+"まで"));
      for(const r of [...data.years,data.total]){
        const row=table.getByRole("row").filter({has:page.getByRole("rowheader",{name:String(r.year||"合計"),exact:true})});
        assert.deepEqual(await row.getByRole("cell").allTextContents(),[String(r.races),yen(r.invest),yen(r.return),signed(r.pnl),r.roi.toFixed(1)+"%"]);
      }
      await page.getByLabel("年",{exact:true}).selectOption("2020");
      await page.getByLabel("月",{exact:true}).selectOption("1");
      const day=page.getByTestId("payout-day-2020-01-05");
      assert.match(await day.innerText(),/2R/);
      assert.match(await day.innerText(),/-¥12,050/);
      await day.click();
      const detail=page.getByTestId("payout-day-detail");
      assert.equal(await detail.getByRole("row").count(),3);
      assert.match(await detail.innerText(),/中山金杯/);
      assert.match(await detail.innerText(),/京都金杯/);
      await page.getByTestId("payout-day-2020-01-06").click();
      await page.getByText("対象レースなし",{exact:true}).waitFor();
      assert.equal(await page.getByRole("button",{name:"前月",exact:true}).isDisabled(),true);
      await page.getByRole("button",{name:"翌月",exact:true}).click();
      assert.equal(await page.getByLabel("月",{exact:true}).inputValue(),"2");
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth),0);
      assert.deepEqual(errors,[]);
      await page.close();
      console.log("payout history E2E PASS:",width);
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
