(function(){
  var reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
  // search
  var q=document.getElementById('q');
  if(q){var out=document.getElementById('results'),data=null,sel=-1;
    fetch('assets/index.json').then(function(r){return r.json()}).then(function(d){data=d;if(q.value)run()});
    function run(){var t=q.value.trim().toLowerCase();out.innerHTML='';sel=-1;if(!t||!data){out.classList.remove('open');return}
      var hits=data.filter(function(r){return r.i.toLowerCase().indexOf(t)>=0||r.b.some(function(b){return b.toLowerCase().indexOf(t)>=0})})
        .sort(function(a,b){var ai=a.i.toLowerCase().indexOf(t)===0,bi=b.i.toLowerCase().indexOf(t)===0;return (bi-ai)||(b.s-a.s)}).slice(0,8);
      hits.forEach(function(r){var li=document.createElement('li'),a=document.createElement('a');a.href=r.u;
        var n=document.createElement('strong');n.textContent=r.i.charAt(0).toUpperCase()+r.i.slice(1);a.appendChild(n);
        var s=document.createElement('span');s.textContent=(r.b.length?r.b.slice(0,2).join(', ')+' · ':'')+r.p+'/'+r.s+' prefer';a.appendChild(s);li.appendChild(a);out.appendChild(li)});
      if(!hits.length){out.innerHTML='<li style="padding:11px 16px;color:#77706a">No match in the tracked states.</li>'}
      out.classList.add('open')}
    q.addEventListener('input',run);
    q.addEventListener('keydown',function(e){var links=out.querySelectorAll('a');if(!links.length)return;
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+links.length)%links.length;
        links.forEach(function(l,i){l.classList.toggle('active',i===sel)})}
      if(e.key==='Enter'){window.location=links[Math.max(sel,0)].href}});
    document.addEventListener('click',function(e){if(!out.contains(e.target)&&e.target!==q)out.classList.remove('open')});}
  // table and list filters
  document.querySelectorAll('[data-filter]').forEach(function(f){var box=document.querySelector(f.getAttribute('data-filter'));
    f.addEventListener('input',function(){var t=f.value.trim().toLowerCase();
      Array.prototype.forEach.call(box.children,function(el){el.style.display=!t||el.textContent.toLowerCase().indexOf(t)>=0?'':'none'})})});
  // reveals, once each
  var targets=document.querySelectorAll('[data-reveal]');
  if('IntersectionObserver' in window){var io=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('is-in');io.unobserve(e.target)}})},{rootMargin:'0px 0px -10% 0px'});
    targets.forEach(function(el){io.observe(el)})}else{targets.forEach(function(el){el.classList.add('is-in')})}
  // the footer wordmark, measured to the width of its box
  document.querySelectorAll('[data-fit]').forEach(function(el){var box=el.parentElement;
    function fit(){el.style.fontSize='100px';var w=el.offsetWidth;if(w>0)el.style.fontSize=(100*box.clientWidth/w)+'px'}
    fit();if(document.fonts)document.fonts.ready.then(fit);if('ResizeObserver' in window)new ResizeObserver(fit).observe(box)});
  // the tour: one loop, each step a window of the pinned section's progress
  var stage=document.getElementById('tour');
  if(stage){var steps=JSON.parse(document.getElementById('tour-data').textContent),n=steps.length;
    var tiles=stage.querySelectorAll('.stagemap .tiles .tile'),bar=stage.querySelector('.bar i'),marks=stage.querySelectorAll('.steps li');
    var k=function(key){return stage.querySelector('[data-k="'+key+'"]')};
    var cls={p:'pref',n:'nonpref',u:'unlisted',x:'nodata'},cur=0,last=-1;marks[0]&&marks[0].classList.add('on');
    var total=k('pref').querySelector('small').outerHTML;
    function show(i){var s=steps[i];cur=i;
      k('count').firstChild.textContent=('0'+(i+1)).slice(-2)+' / '+('0'+n).slice(-2);k('kind').textContent=s.kind;
      k('name').textContent=s.name;k('brands').textContent=s.brands;k('pref').innerHTML=s.pref+total;k('non').textContent=s.non;k('unl').textContent=s.unl;k('url').href=s.url;
      if(!reduced){['name','brands'].forEach(function(key){var el=k(key);el.classList.remove('swap');void el.offsetWidth;el.classList.add('swap')})}
      for(var t=0;t<tiles.length;t++){var c=cls[s.map.charAt(t)];tiles[t].className='tile '+c;tiles[t].title=tiles[t].title.split(':')[0]+': '+c}
      marks.forEach(function(m,j){m.classList.toggle('on',j===i)})}
    function frame(){var r=stage.getBoundingClientRect(),vh=innerHeight;
      if(r.bottom>0&&r.top<vh){var p=Math.min(1,Math.max(0,-r.top/Math.max(1,r.height-vh)));
        if(Math.abs(p-last)>0.00005){last=p;bar.style.transform='scaleX('+p.toFixed(4)+')';
          var i=Math.min(n-1,Math.floor(Math.min(.999,Math.max(0,(p-.04)/.9))*n));if(i!==cur)show(i)}}
      requestAnimationFrame(frame)}
    requestAnimationFrame(frame)}
})();
