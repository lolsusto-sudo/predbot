# ---- Walkout intro: paste at the very bottom of website.py ----
INTRO = """<div id="walk" aria-hidden="true">
<div class="tun">""" + "".join(f'<i style="animation-delay:{n * -.2:.1f}s"></i>' for n in range(8)) + """</div>
<div class="end"></div><u>PREDICT</u><u>COMPETE</u><u>WIN</u><div class="flash"></div>
<div class="rays"></div><div class="fc"><b>APL</b><span>Astrals Prediction League</span></div><small>Tap to skip</small></div>
<script>(function(){var d=document.getElementById('walk'),h=document.documentElement,seen;
try{seen=sessionStorage.getItem('intro');sessionStorage.setItem('intro','1')}
catch(x){seen=document.referrer.indexOf(location.origin)===0}
if(seen){d.remove();return}
h.classList.add('first');
function done(){d.remove();h.classList.remove('first')}d.onclick=done;
d.addEventListener('animationend',function(v){if(v.target===d)done()})})()</script>"""

CSS += """
#walk{position:fixed;inset:0;z-index:20;overflow:hidden;background:#000;animation:out .5s 4.5s forwards}
#walk>*,.tun i{position:absolute}
#walk>:not(small){left:50%;top:50%;translate:-50% -50%}
.tun{width:0;height:0;animation:gone .1s 2.3s forwards}
.tun i{left:-30vmax;top:-30vmax;width:60vmax;height:60vmax;border:1.4vmax solid #f5c542;border-bottom:0;border-radius:50% 50% 0 0;box-shadow:0 0 4vmax #f5c542,inset 0 0 4vmax #f5c542;opacity:0;animation:rush 1.6s cubic-bezier(.6,0,1,.6) infinite}
#walk>.end{width:60vmax;height:60vmax;border-radius:50%;background:radial-gradient(#fff,#fff3b0 12%,#f5c54266 30%,transparent 65%);animation:near 2.3s ease-in both}
#walk u{font:italic 700 clamp(3.5rem,15vw,9rem) 'Barlow Condensed',sans-serif;text-decoration:none;text-shadow:0 0 30px #000,0 0 12px #000;opacity:0;animation:word .65s forwards}
#walk u:nth-of-type(1){animation-delay:.2s}#walk u:nth-of-type(2){animation-delay:.85s}#walk u:nth-of-type(3){animation-delay:1.5s}
#walk>.flash{width:100%;height:100%;background:#fff;opacity:0;animation:flash .8s 2.05s forwards}
#walk>.rays{width:200vmax;height:200vmax;border-radius:50%;background:repeating-conic-gradient(#f5c54255 0 6deg,transparent 6deg 18deg);-webkit-mask:radial-gradient(#000,transparent 65%);mask:radial-gradient(#000,transparent 65%);opacity:0;animation:gone .6s 2.3s reverse forwards,spin 8s linear infinite}
#walk>.fc{width:min(260px,65vw);aspect-ratio:5/7;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;color:#171100;background:linear-gradient(135deg,#a97c12,#fff3b0 45%,#f5c542 60%,#8a6412);clip-path:polygon(9% 0,91% 0,100% 8%,100% 86%,50% 100%,0 86%,0 8%);opacity:0;animation:walk 1.1s 2.35s cubic-bezier(.2,.9,.3,1.15) forwards}
.fc b{font:italic 700 6.5rem/1 'Barlow Condensed',sans-serif;padding-right:.1em}.fc span{font-weight:600;padding:0 24px}
#walk>small{bottom:calc(20px + env(safe-area-inset-bottom,0px));width:100%;text-align:center}
@keyframes rush{from{transform:scale(.04);opacity:0}30%{opacity:.9}to{transform:scale(4);opacity:.2}}
@keyframes near{from{scale:.1}to{scale:2}}
@keyframes word{from{opacity:0;scale:.4}25%,75%{opacity:1;scale:1}to{opacity:0;scale:1.8}}
@keyframes flash{35%{opacity:1}to{opacity:0}}
@keyframes gone{to{opacity:0;visibility:hidden}}
@keyframes spin{to{rotate:360deg}}
@keyframes walk{from{opacity:0;transform:perspective(900px) translateY(25vh) rotateY(540deg) scale(.2)}to{opacity:1;transform:none}}
@keyframes out{to{opacity:0;visibility:hidden}}
html.first .hero,html.first main>*,html.first .card,html.first article{animation-delay:4.5s}
@media(prefers-reduced-motion:reduce){#walk{display:none}}
"""
