self.addEventListener('install',()=>self.skipWaiting());
self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));
self.addEventListener('push',e=>{let d={};try{d=e.data.json()}catch(x){}
 e.waitUntil(self.registration.showNotification(d.title||'DC Sports',{body:d.body||'',icon:'icon-192.png',badge:'icon-192.png',tag:d.tag}))});
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(clients.matchAll({type:'window',includeUncontrolled:true}).then(l=>{
 if(l.length){l[0].postMessage('alerts');return l[0].focus()}return clients.openWindow(self.registration.scope+'?open=alerts')}))});
