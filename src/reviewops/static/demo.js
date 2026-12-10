// Explicit synthetic fixture. No provider calls and no writes to the review database.
export const PRODUCTS = [
  {product_id:'B0DEMO0001',name:'Everyday wireless headphones'},
  {product_id:'B0DEMO0002',name:'Travel insulated bottle'},
  {product_id:'B0DEMO0003',name:'Compact desk lamp'},
];
const complaints = [
  ['Battery life fell to two hours after a few weeks of use.','The left earcup stopped working after a month.','The package arrived late and the box was damaged.'],
  ['The bottle leaks through the lid when placed in a bag.','The coating started peeling after a week of use.','The package arrived late and the box was damaged.'],
  ['The switch stopped working after a month of use.','The brightness controls are difficult to understand.','The package arrived late and the box was damaged.'],
];
export const REVIEWS = PRODUCTS.flatMap((p,pi)=>Array.from({length:96},(_,i)=>{
  const month=Math.floor(i/16)+1, negative=(i%16)<(month+pi), rating=negative?1+i%2:(i%7===0?3:4+i%2);
  return {review_id:`demo-${pi}-${i}`,product_id:p.product_id,rating,
    reviewed_at:`2023-${String(month).padStart(2,'0')}-${String(i%16+3).padStart(2,'0')}T12:00:00Z`,
    excerpt:negative?complaints[pi][i%3]:['Works well for everyday use. Happy with the purchase.','Easy to use and arrived on time.','Good overall, though the instructions could be clearer.'][i%3],
    excerpt_truncated:false,dataset_version:'synthetic-demo-v1'};
}));
export function selectReviews(scope, reviews=REVIEWS){
  return reviews.filter(r=>scope.product_ids.includes(r.product_id)&&r.reviewed_at.slice(0,10)>=scope.date_from&&r.reviewed_at.slice(0,10)<=scope.date_to);
}
export function metrics(rows){
  const total=rows.length, negative=rows.filter(r=>r.rating<=2).length;
  return {total_reviews:total,negative_reviews:negative,neutral_reviews:rows.filter(r=>r.rating===3).length,
    positive_reviews:rows.filter(r=>r.rating>=4).length,reviews_with_text:rows.filter(r=>r.excerpt.trim()).length,
    negative_rate_percent:total?Math.round(negative/total*10000)/100:null,
    average_rating:total?Math.round(rows.reduce((n,r)=>n+r.rating,0)/total*100)/100:null};
}
export function monthly(scope){
  const rows=selectReviews(scope), months=[];
  const cursor=new Date(`${scope.date_from.slice(0,7)}-01T00:00:00Z`);
  while(cursor.toISOString().slice(0,10)<=scope.date_to){
    const month=cursor.toISOString().slice(0,10), key=month.slice(0,7);
    months.push({month,...metrics(rows.filter(r=>r.reviewed_at.startsWith(key)))});
    cursor.setUTCMonth(cursor.getUTCMonth()+1);
  }
  return {scope,months};
}
export function search(scope){
  const query=(scope.query||'').toLowerCase();
  const rows=selectReviews(scope).filter(r=>(!scope.negative_only||r.rating<=2)&&r.excerpt.toLowerCase().includes(query))
    .sort((a,b)=>b.reviewed_at.localeCompare(a.reviewed_at)||a.review_id.localeCompare(b.review_id));
  return {scope,matched_reviews:rows.length,reviews:rows.slice(0,scope.limit||20),
    selection:'Newest matching synthetic reviews',limitations:['Synthetic demo data. Literal search in demo mode.']};
}
export function createDemo(storage){
  let memory;
  try{memory=JSON.parse(storage?.getItem('reviewops-demo-v1')||'null');}catch{memory=null;}
  if(!memory||!Array.isArray(memory.runs)||!Array.isArray(memory.labels)) memory={runs:[],labels:[]};
  function save(){try{storage?.setItem('reviewops-demo-v1',JSON.stringify(memory));}catch{/* Session still works if storage is disabled. */}}
  const summary=scope=>({scope,metrics:metrics(selectReviews(scope)),dataset_versions:['synthetic-demo-v1'],limitations:['Synthetic demo data, not real customer feedback.']});
  return async function demo(path,body,method='GET'){
    if(path.startsWith('/configuration')) return {database_configured:false,model_configured:false,provider:'demo',model:'No model calls'};
    if(path.startsWith('/products'))return {products:PRODUCTS.map(p=>({...p,total_reviews:96,date_from:'2023-01-03',date_to:'2023-06-18'})),has_more:false};
    if(path==='/analytics/summary')return summary(body);
    if(path==='/analytics/monthly')return monthly(body);
    if(path==='/analytics/compare'){
      const current=summary(body), baseline=summary({...body,date_from:body.baseline_date_from,date_to:body.baseline_date_to});
      return {current,baseline,status:current.metrics.total_reviews&&baseline.metrics.total_reviews?'available':'insufficient_data',
        negative_rate_change_percentage_points:current.metrics.total_reviews&&baseline.metrics.total_reviews?
          Math.round(10000*(current.metrics.negative_reviews/current.metrics.total_reviews-baseline.metrics.negative_reviews/baseline.metrics.total_reviews))/100:null};
    }
    if(path==='/reviews/search')return search(body);
    if(path==='/analytics/themes'){
      const negatives=selectReviews(body).filter(r=>r.rating<=2), ids=new Set(negatives.map(r=>r.review_id)),labels=memory.labels.filter(l=>ids.has(l.review_id)),den=new Set(labels.map(l=>l.review_id)).size;
      return {negative_reviews:negatives.length,labelled_reviews:den,themes:[...new Set(labels.map(l=>l.theme))].map(theme=>{
        const reviews=labels.filter(l=>l.theme===theme).length;
        return {theme,reviews,percent_of_labelled:Math.round(reviews/den*10000)/100};
      }),limitations:['Human-labelled synthetic reviews only. Multiple labels are allowed.']};
    }
    if(/^\/reviews\/[^/]+\/labels$/.test(path)){
      const review_id=path.split('/')[2];
      if(!memory.labels.some(l=>l.review_id===review_id&&l.theme===body.theme))memory.labels.push({review_id,...body});
      save();return {review_id,...body};
    }
    if(path==='/investigations/preview'){
      const evidence=search({...body,negative_only:true,limit:20});
      return {request:body,metrics:summary(body),evidence,coverage:{eligible_negative_text_reviews:evidence.matched_reviews,selected_reviews:evidence.reviews.length,selection_limit:20,all_eligible_reviews_selected:evidence.reviews.length===evidence.matched_reviews,truncated_excerpts:0}};
    }
    if(path==='/runs'&&method==='POST'){
      const evidence=search({...body,negative_only:true,limit:20}), unique=[...new Set(evidence.reviews.map(r=>r.excerpt))].slice(0,3);
      const findings=unique.map((quote,i)=>{const review=evidence.reviews.find(r=>r.excerpt===quote);return {complaint_id:`c${i+1}`,statement:`A reviewer reported: ${quote}`,source_ids:[review.review_id],citations:[{review_id:review.review_id,quote}]};});
      const report={investigation_id:crypto.randomUUID(),status:findings.length?'completed':'insufficient_evidence',findings,
        suggested_explanations:findings.map(f=>({statement:'The cause is not established. Reproduce the reported issue and inspect the relevant support records.',complaint_ids:[f.complaint_id]})),
        recommended_actions:findings.map(f=>({statement:`Investigate the issue in ${f.complaint_id.toUpperCase()}.`,rationale:'Start with the cited report, reproduce the conditions, and document the result before deciding on a change.',complaint_ids:[f.complaint_id]})),
        sources:evidence.reviews,metrics:summary(body),coverage:{eligible_negative_text_reviews:evidence.matched_reviews,selected_reviews:evidence.reviews.length,all_eligible_reviews_selected:evidence.matched_reviews===evidence.reviews.length,truncated_excerpts:0},model_run:null,
        limitations:['Synthetic demonstration. Report assembled from fixed templates; no AI model was called.','Selected excerpts do not establish complaint prevalence or causes.','Approvals record a decision only. No external action is executed.']};
      memory.runs.unshift({investigation_id:report.investigation_id,request:body,report,created_at:new Date().toISOString(),decisions:[]});save();return report;
    }
    if(path.startsWith('/runs?')||path==='/runs')return {runs:memory.runs,has_more:false};
    if(path.startsWith('/runs/')){
      const parts=path.split('/'),saved=memory.runs.find(r=>r.investigation_id===parts[2]);
      if(!saved)throw Error('Report not found.');
      if(parts[3]==='actions'){
        const index=Number(parts[4]);
        if(saved.decisions.some(d=>d.action_index===index))throw Error('This action already has a decision.');
        saved.decisions.push({...body,action_index:index,decided_at:new Date().toISOString()});save();
        return {decision:body.decision,executed:false};
      }
      return saved;
    }
    if(path==='/imports'&&method==='GET')return {imports:[]};
    throw Error('This operation requires a live database. Switch to live mode in Connection.');
  };
}
