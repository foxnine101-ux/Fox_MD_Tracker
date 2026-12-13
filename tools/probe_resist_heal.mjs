import fs from 'fs'; import path from 'path'; import {pathToFileURL} from 'url';
const R=process.argv[2]+'/engine';
const C={};
async function load(f){ try{ const m=await import(pathToFileURL(f).href); for(const [k,v] of Object.entries(m)) if(typeof v==='number') C[k]=v; }catch(e){ console.error('skip',f,String(e).slice(0,80)); } }
for(const f of fs.readdirSync(R+'/const')) if(f.endsWith('.js')) await load(R+'/const/'+f);
for(const f of fs.readdirSync(R+'/equip')) if(f.endsWith('.dat.js')) await load(R+'/equip/'+f);
await load(R+'/skill/skill.dat.js');
console.error('consts',Object.keys(C).length, C.ITEM_ID_GUARDIAN_OF_SOUL, C.SKILL_ID_FAITH, C.ITEM_SP_RESIST_ELM_FIRE);
const full=fs.readFileSync(R+'/status/resist-heal.js','utf8'); const a=full.indexOf('export function ApplyAdditionalResistElement'); const b=full.indexOf('\n}\n',a);
let src=full.slice(a,b+3).replace(/^export /,'');
const idents=new Set(); for(const m of src.matchAll(/(EquipNumSearch|EquipNumSearchMIG|CardNumSearch)\(\s*([A-Za-z_0-9]+)/g)) { if(m[2]!=='i') idents.add((m[1]==='CardNumSearch'?'C:':'E:')+m[2]); }
const skills=new Set(); for(const m of src.matchAll(/(SKILL_ID_[A-Z0-9_]+)/g)) skills.add(m[1]);
for(let i=2143;i<=2152;i++) idents.add('E:'+i);
const st={}; let active=new Set(), cards=new Set(), sk={};
const tokA=new Array(400).fill(0); const tok=new Proxy(tokA,{set:(t,k,v)=>{ if(false&&v) console.error('SET',k,v); t[k]=v; return true; }});
const reset=()=>{ Object.assign(st,{n_A_HEAD_DEF_PLUS:0,n_A_BODY_DEF_PLUS:0,n_A_SHOULDER_DEF_PLUS:0,n_A_SHOES_DEF_PLUS:0,n_A_SHIELD_DEF_PLUS:0,n_A_Weapon_ATKplus:0,n_A_Weapon2_ATKplus:0,n_A_BaseLV:1,SU_STR:1,SU_AGI:1,SU_VIT:1,SU_INT:1,SU_DEX:1,SU_LUK:1,n_A_Arrow:-1,n_A_JOB:0}); tok.fill(0); sk={}; };
const val=(x)=>/^\d+$/.test(x)?+x:C[x];
const scope=new Proxy({}, {has:(t,k)=>typeof k==='string' && !['Math','Number','Array','Object','undefined','console'].includes(k),
 get:(t,k)=>{ if(k===Symbol.unscopables) return undefined;
  if(k==='n_tok') return tok;
  if(k in st) return st[k];
  if(k==='n_A_Equip') return new Proxy([],{get:()=>-1});
  if(k==='EquipNumSearch'||k==='EquipNumSearchMIG') return (id)=>{ if(false&&id===1431) console.error('ENS',id,[...active]); return active.has(id)?1:0; };
  if(k==='CardNumSearch') return (id)=>cards.has(id)?1:0;
  if(k==='LearnedSkillSearch') return (id)=>sk[id]||0;
  if(k==='UsedSkillSearch') return ()=>0;
  if(k==='ROUNDDOWN') return Math.floor; if(k==='ApplySpecModify') return (i,v)=>v; if(k==='n_A_PassSkill7') return new Proxy([],{get:()=>0});
  if(k in C) return C[k];
  if(k.startsWith('g_')) return new Proxy({}, {get:(t,p)=>p==='GetConf'?(()=>0):0});
  return ()=>0; },
 set:(t,k,v)=>{ st[k]=v; return true; }});
const fn=new Function('scope','with(scope){ '+src+'\n return ApplyAdditionalResistElement; }')(scope);
const run=()=>{ tok.fill(0); fn(); return tok.slice(60,70).map(x=>Number.isFinite(x)?x:0); };
const eq=(a,b)=>a.every((x,i)=>x===b[i]);
const slots=['n_A_HEAD_DEF_PLUS','n_A_BODY_DEF_PLUS','n_A_SHOULDER_DEF_PLUS','n_A_SHOES_DEF_PLUS','n_A_SHIELD_DEF_PLUS','n_A_Weapon_ATKplus','n_A_Weapon2_ATKplus'];
const out={};
function probe(label, setActive, setCards){
  reset(); active=new Set(setActive); cards=new Set(setCards||[]);
  const base=run(); const rec={};
  if(base.some(x=>x)) rec.b=base;
  for(const s of slots){ const tb=[]; for(let r=0;r<=20;r++){ reset(); st[s]=r; tb.push(run().map((x,i)=>x-base[i])); } if(tb.some(d=>d.some(x=>x))) (rec.ref=rec.ref||{})[s]=tb; }
  { const tb=[]; for(let r=0;r<=20;r++){ reset(); for(const s of slots) st[s]=r; tb.push(run()); }
    const sum=tb.map((_,r)=>base.map((b,i)=>b+Object.values(rec.ref||{}).reduce((a,t)=>a+t[r][i],0))); // slots only partially: compare rough
    if(tb.some((d,r)=>!eq(d,sum[r]))) rec.all=tb.map(d=>d.map((x,i)=>x-base[i])); }
  { const lv=[]; let prev=null; for(let L=1;L<=200;L++){ reset(); st.n_A_BaseLV=L; const d=run().map((x,i)=>x-base[i]); if(!prev||!eq(prev,d)){ lv.push([L,d]); prev=d; } } if(lv.length>1) rec.lv=lv; }
  for(const s of skills){ const id=C[s]; if(id==null) continue; const tb=[]; for(let l=0;l<=10;l++){ reset(); sk={[id]:l}; tb.push(run().map((x,i)=>x-base[i])); } if(tb.some(d=>d.some(x=>x))) (rec.sk=rec.sk||{})[s]=tb; }
  if(Object.keys(rec).length) out[label]=rec;
}
probe('__char__',[]);
for(const x of idents){ const nm=x.slice(2), v=val(nm); if(v==null){ out['?'+x]={unresolved:1}; continue; } const isCard=x[0]==='C'; probe(x, isCard?[]:[v], isCard?[v]:[]); }

console.error('done', Object.keys(out).length, 'of', idents.size);


process.stdout.write(JSON.stringify({C:Object.fromEntries(Object.entries(C).filter(([k])=>/^(ITEM_ID_|CARD_ID_|SKILL_ID_|ITEM_SET_ID_|CARD_SET_ID_)/.test(k))), out}));
