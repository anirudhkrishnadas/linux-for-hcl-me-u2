# read only: the power chip's charge counter (AXP20x, B0-B7) in mAh; also the sleep statistics
import os,fcntl,ctypes,stat,time
n='/tmp/i2cdev2'; mj=open('/sys/class/i2c-dev/i2c-2/dev').read().strip().split(':')
if not os.path.exists(n): os.mknod(n,stat.S_IFCHR|0o600,os.makedev(int(mj[0]),int(mj[1])))
class M(ctypes.Structure): _fields_=[('a',ctypes.c_uint16),('f',ctypes.c_uint16),('l',ctypes.c_uint16),('b',ctypes.c_char_p)]
class X(ctypes.Structure): _fields_=[('m',ctypes.POINTER(M)),('n',ctypes.c_uint32)]
f=os.open(n,os.O_RDWR)
def reg(r): o=ctypes.create_string_buffer(1); m=(M*2)(M(0x34,0,1,bytes([r])),M(0x34,1,1,ctypes.cast(o,ctypes.c_char_p))); fcntl.ioctl(f,0x0707,X(m,2)); return o.raw[0]
def read():
    v=[reg(0xB0+i) for i in range(8)]; hz=25*2**(reg(0x84)>>6); c=int.from_bytes(bytes(v[:4]),'big'); d=int.from_bytes(bytes(v[4:]),'big'); k=65536*.5/3600/hz; return round(c*k,2),round(d*k,2),hz,c,d
if __name__=='__main__':
    print('adc on 0x%02x, rate 0x%02x, counter control 0x%02x'%(reg(0x82),reg(0x84),reg(0xB8)))
    a=read(); t=time.time(); time.sleep(8); b=read(); print(a,b,'seconds %.1f'%(time.time()-t)); r=lambda p: open('/sys/class/power_supply/battery/'+p).read().strip(); print('driver says',r('current_now'),r('status'))
os.unlink(n)
