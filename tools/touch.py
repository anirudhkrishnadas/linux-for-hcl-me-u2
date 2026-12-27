# on the tablet: python3 touch.py "tap 100 200;wait 1;shot home;..." ; writes /tmp/shots/NAME.raw
import sys,os,time,struct,glob,mmap
ev={}
for q in glob.glob('/sys/class/input/event*'): ev[open(q+'/device/name').read().strip()]='/dev/input/'+os.path.basename(q)
t=os.open(next(v for k,v in ev.items() if k.startswith('ft5x')),os.O_WRONLY); k=os.open(ev['adc_keypad'],os.O_WRONLY); lock=os.open(ev['key_input'],os.O_WRONLY); os.makedirs('/tmp/shots',exist_ok=True)
def e(f,*l):
    n=time.time(); os.write(f,b''.join(struct.pack('<IIHHi',int(n),int(n%1*1e6),*x) for x in l))
try: turn=int(open('/tmp/turn').read())
except OSError: turn=0
def down(x,y):
    if turn==1: x,y=y,479-x
    elif turn==3: x,y=799-y,x
    elif turn==2: x,y=799-x,479-y
    e(t,(3,53,x),(3,54,y),(1,330,1),(0,0,0))
def up(): e(t,(1,330,0),(0,0,0))
for c in ' '.join(sys.argv[1:]).split(';'):
    p=c.split()
    if not p: continue
    if p[0]=='tap': down(int(p[1]),int(p[2])); time.sleep(.06); up(); time.sleep(.25)
    elif p[0]=='drag':
        x0,y0,x1,y1=map(int,p[1:5]); n=int(p[5]) if len(p)>5 else 12; down(x0,y0)
        for i in range(1,n+1): time.sleep(.016); down(x0+(x1-x0)*i//n,y0+(y1-y0)*i//n)
        if len(p)>6: time.sleep(.3)
        up(); time.sleep(.2)
    elif p[0]=='key':   # 116 is the lock button, which sits on another chip than the rest
        q=lock if p[1]=='116' else k; e(q,(1,int(p[1]),1),(0,0,0)); time.sleep(.05); e(q,(1,int(p[1]),0),(0,0,0)); time.sleep(.2)
    elif p[0]=='ghost':   # another key brushes past, then the volume key
        g=int(p[1]); e(k,(1,g,1),(0,0,0)); time.sleep(.04); e(k,(1,g,0),(0,0,0)); time.sleep(.02); e(k,(1,114,1),(0,0,0)); time.sleep(.12); e(k,(1,114,0),(0,0,0)); time.sleep(.02); e(k,(1,g,1),(0,0,0)); time.sleep(.04); e(k,(1,g,0),(0,0,0))
    elif p[0]=='wait': time.sleep(float(p[1]))
    elif p[0]=='shot':
        with open('/dev/graphics/fb0','rb') as f: open('/tmp/shots/'+p[1]+'.raw','wb').write(f.read(800*480*4))
