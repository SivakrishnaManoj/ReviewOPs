import test from 'node:test';
import assert from 'node:assert/strict';
import {createDemo,metrics,monthly,search,selectReviews,REVIEWS} from '../../src/reviewops/static/demo.js';
const scope={product_ids:['B0DEMO0001'],date_from:'2023-01-01',date_to:'2023-06-30'};
test('scope filters use inclusive dates and keep products isolated',()=>{
  assert.equal(selectReviews(scope).length,96);
  assert.equal(selectReviews({...scope,date_from:'2023-01-03',date_to:'2023-01-03'}).length,1);
  assert.equal(REVIEWS.length,288);
});
test('empty denominators remain unknown',()=>{
  assert.equal(metrics([]).average_rating,null);
  assert.equal(metrics([]).negative_rate_percent,null);
});
test('negative totals and percentages derive from all ratings',()=>{
  const m=metrics(selectReviews(scope));assert.equal(m.total_reviews,96);
  assert.equal(m.negative_reviews,21);assert.equal(m.negative_rate_percent,21.88);
  assert.equal(m.negative_reviews+m.neutral_reviews+m.positive_reviews,m.total_reviews);
});
test('monthly report includes empty months and search is bounded',()=>{
  assert.equal(monthly({...scope,date_to:'2023-07-31'}).months.at(-1).total_reviews,0);
  const result=search({...scope,negative_only:true,limit:5});assert.equal(result.matched_reviews,21);assert.equal(result.reviews.length,5);
  assert.ok(result.reviews.every(r=>r.rating<=2));
});
test('saved demo reports, immutable decisions and label denominators survive reload',async()=>{
  const values=new Map(),storage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)};
  let api=createDemo(storage);
  const report=await api('/runs',{...scope,question:'What should we investigate?'},'POST');
  assert.equal(report.model_run,null);assert.equal(report.coverage.selected_reviews,20);
  for(const finding of report.findings)for(const c of finding.citations)assert.ok(report.sources.find(r=>r.review_id===c.review_id).excerpt.includes(c.quote));
  await api(`/runs/${report.investigation_id}/actions/0/decision`,{decision:'approved',reviewer:'Test'},'POST');
  await assert.rejects(api(`/runs/${report.investigation_id}/actions/0/decision`,{decision:'rejected'},'POST'));
  const review=report.sources[0].review_id;
  await api(`/reviews/${review}/labels`,{theme:'quality',reviewer:'Test'},'POST');
  await api(`/reviews/${review}/labels`,{theme:'delivery',reviewer:'Test'},'POST');
  api=createDemo(storage);
  assert.equal((await api('/runs')).runs.length,1);
  assert.equal((await api(`/runs/${report.investigation_id}`)).decisions[0].decision,'approved');
  const themes=await api('/analytics/themes',scope);assert.equal(themes.labelled_reviews,1);assert.equal(themes.themes[0].percent_of_labelled,100);
});
