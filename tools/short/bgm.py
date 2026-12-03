import numpy as np, scipy.io.wavfile as w
sr=44100; bpm=112; beat=60/bpm; dur=32.5
import sys
if len(sys.argv)>1: dur=float(sys.argv[1])
n=int(sr*dur); L=np.zeros(n); R=np.zeros(n)
def f(m): return 440*2**((m-69)/12)
def bell(m,t0,len_,vol,pan=0):
    i=int(t0*sr); k=int(min(len_+1.2,dur-t0)*sr)
    if k<=0: return
    t=np.arange(k)/sr; fr=f(m)
    s=(np.sin(2*np.pi*fr*t)+0.35*np.sin(2*np.pi*fr*2*t)*np.exp(-t*6)+0.12*np.sin(2*np.pi*fr*3.01*t)*np.exp(-t*9))
    env=np.exp(-t*2.6)*np.minimum(1,t/0.004)
    s=s*env*vol; e=min(n,i+k); s=s[:e-i]
    L[i:e]+=s*(1-pan)/1; R[i:e]+=s*(1+pan)/1
def pad(ms,t0,len_,vol):
    i=int(t0*sr); k=int(min(len_,dur-t0)*sr)
    if k<=0: return
    t=np.arange(k)/sr; s=0
    for m in ms: s=s+np.sin(2*np.pi*f(m)*t)+0.2*np.sin(2*np.pi*f(m)*2*t)
    env=np.minimum(1,t/0.25)*np.minimum(1,(len_-t)/0.3).clip(0)
    s=s*env*vol; e=min(n,i+k); L[i:e]+=s[:e-i]; R[i:e]+=s[:e-i]
# C G Am F
chords=[[60,64,67],[55,59,62],[57,60,64],[53,57,60]]
bass=[36,43,45,41]
mel=[[72,76,79,76, 74,72,74,76],[74,71,74,79, 77,76,74,71],[72,76,81,79, 76,74,72,76],[77,76,74,72, 74,76,72,None]]
bar=4*beat; t=0; b=0
while t<dur:
    c=b%4
    pad(chords[c],t,bar,0.045)
    for q in range(4): bell(bass[c]+12 if q%2 else bass[c],t+q*beat,beat,0.10,-0.2)
    if b>=1:
        for j,m in enumerate(mel[c] if b%8<4 else mel[(c+2)%4]):
            if m: bell(m,t+j*beat/2,beat/2,0.13,0.25)
    for q in range(8): bell(96 if q%2 else 91,t+q*beat/2,0.05,0.012,0.4)  # soft tick
    t+=bar; b+=1
x=np.stack([L,R],1); x/=np.abs(x).max()*1.12
fi=int(0.5*sr); fo=int(2.0*sr)
x[:fi]*=np.linspace(0,1,fi)[:,None]; x[-fo:]*=np.linspace(1,0,fo)[:,None]
w.write(sys.argv[2] if len(sys.argv)>2 else "bgm.wav",sr,(x*32767).astype(np.int16))
