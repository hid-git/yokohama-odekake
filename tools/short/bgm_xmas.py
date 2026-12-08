# クリスマス用のBGM。「ジングルベル」（1857年、作者の死後100年以上たったパブリックドメインの曲）のサビを
# オルゴール＋鈴（スレイベル）で自作の音にしたもの。使い方：python3 bgm_xmas.py 秒数 出力.wav
import numpy as np, scipy.io.wavfile as w, sys
sr=44100; bpm=136; beat=60/bpm; dur=float(sys.argv[1]) if len(sys.argv)>1 else 30.5
n=int(sr*dur); L=np.zeros(n); R=np.zeros(n); rng=np.random.default_rng(7)
def f(m): return 440*2**((m-69)/12)
def add(s,t0,pan):
    i=int(t0*sr)
    if i>=n: return
    e=min(n,i+len(s)); s=s[:e-i]; L[i:e]+=s*(1-pan); R[i:e]+=s*(1+pan)
def bell(m,t0,vol,pan=0,dec=2.6):
    t=np.arange(int(1.6*sr))/sr; fr=f(m)
    s=np.sin(2*np.pi*fr*t)+0.35*np.sin(2*np.pi*fr*2*t)*np.exp(-t*6)+0.15*np.sin(2*np.pi*fr*3.01*t)*np.exp(-t*9)
    add(s*np.exp(-t*dec)*np.minimum(1,t/0.004)*vol,t0,pan)
from scipy.signal import butter, lfilter
_bb,_ba=butter(4,[5500/(sr/2),13000/(sr/2)],btype="band")
def sleigh(t0,vol):  # クリスマスの鈴（スレイベル）の「シャン」：たくさんの小さな鈴がぶつかる細かい粒を、高い音だけ残して重ねる
    L_=int(0.28*sr); t=np.arange(L_)/sr; s=np.zeros(L_)
    for k in range(40):  # 鈴の粒（はじめに多く、だんだん減る）
        d=int(rng.uniform(0,0.12)*sr)
        if d>=L_: continue
        fr=rng.uniform(6000,11000); m=L_-d
        g=np.sin(2*np.pi*fr*t[:m])*np.exp(-t[:m]*rng.uniform(40,80))*rng.uniform(0.3,1)
        s[d:]+=g
    nz=lfilter(_bb,_ba,rng.normal(0,1,L_))*np.exp(-t*10)*0.4
    s=(s/8+nz)*np.minimum(1,t/0.03)
    add(s*vol,t0,0.15)
def pad(ms,t0,len_,vol):
    t=np.arange(int(len_*sr))/sr; s=0
    for m in ms: s=s+np.sin(2*np.pi*f(m)*t)+0.2*np.sin(2*np.pi*f(m)*2*t)
    add(s*np.minimum(1,t/0.2)*np.minimum(1,(len_-t)/0.3).clip(0)*vol,t0,0)
E,F,G,A,C5,D,C,B=76,77,79,81,84,74,72,71
# ジングルベルのサビ（拍の長さで）
mel=[(E,1),(E,1),(E,2),(E,1),(E,1),(E,2),(E,1),(G,1),(C,1.5),(D,.5),(E,4),
     (F,1),(F,1),(F,1.5),(F,.5),(F,1),(E,1),(E,1),(E,.5),(E,.5),(E,1),(D,1),(D,1),(E,1),(D,2),(G,2),
     (E,1),(E,1),(E,2),(E,1),(E,1),(E,2),(E,1),(G,1),(C,1.5),(D,.5),(E,4),
     (F,1),(F,1),(F,1.5),(F,.5),(F,1),(E,1),(E,1),(E,.5),(E,.5),(G,1),(G,1),(F,1),(D,1),(C,4)]
# 1小節ごとの和音（C C C C / F C D7 G / C C C C / F C G C）
prog=[[60,64,67]]*4+[[65,69,72],[60,64,67],[62,66,72],[55,59,62]]+[[60,64,67]]*4+[[65,69,72],[60,64,67],[55,59,65],[60,64,67]]
bass=[48]*4+[41,48,50,43]+[48]*4+[41,48,43,48]
bar=4*beat; start=bar  # 1小節目は鈴と伴奏だけ
song=16*bar
t0=0.0
while t0<dur:
    for b in range(16):
        tb=t0+start+b*bar if t0==0 else t0+b*bar
        if tb>=dur: break
        pad(prog[b],tb,bar,0.04)
        for q in range(4): bell(bass[b]+(7 if q%2 else 0),tb+q*beat,0.09,-0.25,3.5)
    tm=t0+start if t0==0 else t0
    for m,l in mel:
        if tm>=dur: break
        bell(m,tm,0.14,0.2); bell(m-12,tm,0.04,0.2); tm+=l*beat
    t0=(t0+start if t0==0 else t0)+song
# 鈴は最初から最後まで8分で
k=0
import os, subprocess
SE=os.path.join(os.path.dirname(os.path.abspath(__file__)),"se","otologic_sleigh_bells04-10_136bpm.mp3")
if not os.path.exists(SE):  # 素材がないときは自作の鈴
    while k*2*beat<dur:
        sleigh(k*2*beat,0.025); k+=1
for b in range(1):  # 前奏の伴奏
    pad([60,64,67],0,bar,0.04)
    for q in range(4): bell(48+(7 if q%2 else 0),q*beat,0.09,-0.25,3.5)
x=np.stack([L,R],1); x/=np.abs(x).max()*1.12
if os.path.exists(SE):  # OtoLogicのスレイベル（CC BY 4.0）を薄く重ねる。拍の頭（前奏の1拍目）にそろえる
    raw=subprocess.run(["ffmpeg","-v","error","-i",SE,"-f","s16le","-ac","2","-ar",str(sr),"-"],capture_output=True,check=True).stdout
    b=np.frombuffer(raw,np.int16).reshape(-1,2).astype(float)/32767
    b=b[:n] if len(b)>=n else np.pad(b,((0,n-len(b)),(0,0)))
    mus=np.sqrt((x**2).mean()); bel=np.sqrt((b**2).mean())+1e-9
    x=x+b*(mus/bel)*float(os.environ.get("SLEIGH_LEVEL","0.22"))
    x/=max(1,np.abs(x).max()/0.89)
fi=int(0.3*sr); fo=int(2.0*sr)
x[:fi]*=np.linspace(0,1,fi)[:,None]; x[-fo:]*=np.linspace(1,0,fo)[:,None]
w.write(sys.argv[2] if len(sys.argv)>2 else "bgm_xmas.wav",sr,(x*32767).astype(np.int16))
