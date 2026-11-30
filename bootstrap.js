import {i as react,t as reactDOM} from './framework-D_rUT4EX.js';
import Dashboard from './dashboard-DdBvYyhx.js';
const node=document.getElementById('root');
try {
 const response=await fetch(new URL('./brief.json',import.meta.url),{cache:'no-store'});
 if(!response.ok)throw new Error('HTTP '+response.status);
 const data=await response.json();
 if(!Array.isArray(data.briefs)||!data.briefs.length)throw new Error('No briefings');
 const initial=data.briefs.slice().sort((a,b)=>b.asOf.localeCompare(a.asOf))[0];
 reactDOM().createRoot(node).render(react().createElement(Dashboard,{initial}));
} catch(error) {
 node.textContent='브리핑을 불러오지 못했습니다. 새로고침 후 다시 시도하세요.';
 console.error(error);
}
