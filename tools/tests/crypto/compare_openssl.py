"""Compare the kernel crypto table with OpenSSL. Started by run.sh."""
import ctypes as C, os, random, sys, hashlib, hmac, subprocess, time
os.add_dll_directory(sys.argv[2]); L=C.CDLL(sys.argv[1]); O=C.CDLL("libcrypto-4-x64.dll")
R=random.Random(int(sys.argv[3])); rb=lambda n: bytes(R.getrandbits(8) for _ in range(n))
u=C.c_ulonglong; b=C.create_string_buffer; sd=lambda: R.choice([0,R.getrandbits(31)|1]); L.t_cts.restype=u
for f in ("EVP_CIPHER_CTX_new","EVP_CIPHER_fetch"): getattr(O,f).restype=C.c_void_p
def evp(name,key,iv,data,enc,aad=None,tag=None,pad=0):
    ctx=C.c_void_p(O.EVP_CIPHER_CTX_new()); ci=C.c_void_p(O.EVP_CIPHER_fetch(None,name.encode(),None)); assert ci.value,name
    n=C.c_int()
    assert O.EVP_CipherInit_ex(ctx,ci,None,None,None,enc)==1
    if aad is not None: assert O.EVP_CIPHER_CTX_ctrl(ctx,9,len(iv),None)==1
    assert O.EVP_CipherInit_ex(ctx,None,None,key,iv,enc)==1,name
    O.EVP_CIPHER_CTX_set_padding(ctx,0); out=b(len(data)+64)
    if aad: assert O.EVP_CipherUpdate(ctx,None,C.byref(n),aad,len(aad))==1
    m=0
    if data: assert O.EVP_CipherUpdate(ctx,out,C.byref(n),data,len(data))==1; m=n.value
    f=b(64); assert O.EVP_CipherFinal_ex(ctx,f,C.byref(n))==1; r=out.raw[:m]; t=None
    if aad is not None and enc: t=b(16); assert O.EVP_CIPHER_CTX_ctrl(ctx,16,16,t)==1; t=t.raw
    O.EVP_CIPHER_CTX_free(ctx); O.EVP_CIPHER_free(ci); return r,t
def ip(d): x=b(d+b"\0"*32,len(d)+32); return x
cnt={}
def ok(n,c,*a):
    cnt[n]=cnt.get(n,0)+1
    if not c: print("FAIL",n,a); sys.exit(1)
L.t_init(); ok("context sizes",L.t_sizes()==0,L.t_sizes())
H=["md5","sha1","sha256","sha384","sha512"]
for i in range(1500):
    w=i%5; n=R.choice([i//5,R.randrange(700)]); d=rb(n); o=b(64); z=L.t_hash(w,u(n),d,sd(),o); ok(H[w],o.raw[:z]==hashlib.new(H[w],d).digest(),n)
    L.t_hash1(w,u(n),d,o); ok(H[w],o.raw[:z]==hashlib.new(H[w],d).digest(),n)
    k=rb(R.randrange(1,200)); z=L.t_hmac(w,u(len(k)),k,u(n),d,sd(),o); ok("hmac",o.raw[:z]==hmac.new(k,d,H[w]).digest(),n)
for i in range(500):
    kn=R.choice([16,24,32]); k=rb(kn); iv=rb(16); n=16*R.randrange(20); d=rb(n)
    for m in (0,1):
        x=ip(d); src=x if i&1 else d; rc=L.t_cbc(m,u(kn),k,iv,u(n),src,x,sd()); ok("aes-cbc",rc==0 and x.raw[:n]==evp(f"AES-{kn*8}-CBC",k,iv,d,1-m)[0],m,n)
    kn=R.choice([16,24]); k=rb(kn); iv=rb(8); n=8*R.randrange(20); d=rb(n)
    for m in (0,1):
        x=ip(d); src=x if i&1 else d; rc=L.t_cbc(2+m,u(kn),k,iv,u(n),src,x,sd()); ok("3des-cbc",rc==0 and x.raw[:n]==evp("DES-EDE3-CBC" if kn==24 else "DES-EDE-CBC",k,iv,d,1-m)[0],m,kn,n)
        rc=L.t_ecb(2+m,u(kn),k,u(n),d,x); ok("3des-ecb",rc==0 and x.raw[:n]==evp("DES-EDE3-ECB" if kn==24 else "DES-EDE-ECB",k,None,d,1-m)[0],m)
        # single DES == EDE3 with K,K,K
        rc=L.t_ecb(m,u(8),k[:8],u(n),d,x); ok("des-ecb",rc==0 and x.raw[:n]==evp("DES-EDE3-ECB",k[:8]*3,None,d,1-m)[0],m)
    kn=R.choice([16,32]); k1,k2=rb(kn),rb(kn); iv=rb(16); n=16*R.randrange(1,40); d=rb(n)
    for m in (0,1):
        x=ip(d); src=x if i&1 else d; rc=L.t_xts(m,u(kn),k1,k2,iv,u(n),src,x,sd()); ok("aes-xts",rc==0 and x.raw[:n]==evp(f"AES-{kn*8}-XTS",k1+k2,iv,d,1-m)[0],m,n)
    kn=R.choice([16,32]); k=rb(kn); iv=rb(16); n=R.randrange(16,120); d=rb(n)
    # CS3 = CBC of zero-padded data, last two blocks swapped, cut to n
    p=evp(f"AES-{kn*8}-CBC",k,iv,d+bytes(-n%16),1)[0]
    ref=p if n==16 else (p[:-32]+p[-16:]+p[-32:-16])[:n]
    x=ip(d); r=L.t_cts(0,u(kn),k,iv,u(n),x if i&1 else d,x); ok("cts3",r==n and x.raw[:n]==ref,n)
    x=ip(ref); r=L.t_cts(1,u(kn),k,iv,u(n),x if i&1 else ref,x); ok("cts3",r==n and x.raw[:n]==d,n)
for i in range(1500):
    kn=R.choice([16,24,32]); k=rb(kn); mode=i%3; ivn=12 if mode or R.random()<.5 else R.randrange(1,60); iv=rb(ivn)
    if mode==2 and i%2: iv=iv[:4]+b"\0\0\0\xff\xff\xff\xff\xff"
    a=rb(R.choice([0,R.randrange(100)])); n=R.choice([0,R.randrange(300)]); d=rb(n)
    eff=iv if mode<2 else iv[:4]+((int.from_bytes(iv[4:],"big")+1)%2**64).to_bytes(8,"big")
    ct,t=evp(f"AES-{kn*8}-GCM",k,eff,d,1,a); tn=R.choice([16,16,12,8]); iv2=b(iv,len(iv)); tg=b(16); x=ip(d)
    rc=L.t_gcm(0,mode,u(kn),k,u(ivn),iv2,u(len(a)),a,u(n),x if i&1 else d,x,u(tn),tg,sd()); ok("aes-gcm",rc==0 and x.raw[:n]==ct and tg.raw[:tn]==t[:tn] and iv2.raw==eff,mode,ivn,n)
    iv2=b(iv,len(iv)); tg=b(t[:tn],16); x=ip(ct); rc=L.t_gcm(1,mode,u(kn),k,u(ivn),iv2,u(len(a)),a,u(n),x if i&1 else ct,x,u(tn),tg,sd()); ok("aes-gcm",rc==0 and x.raw[:n]==d,rc)
    bad=bytearray(t[:tn]); bad[R.randrange(tn)]^=1<<R.randrange(8); iv2=b(iv,len(iv)); tg=b(bytes(bad),16); rc=L.t_gcm(1,mode,u(kn),k,u(ivn),iv2,u(len(a)),a,u(n),ct,x,u(tn),tg,sd()); ok("gcm rejects bad tag",rc not in(0,100) and tg.raw[:tn]==t[:tn],rc)
    k=rb(32); nn=rb(12); ct,t=evp("ChaCha20-Poly1305",k,nn,d,1,a); x=ip(d); tg=b(16)
    rc=L.t_ccp(0,k,nn,u(len(a)),a,u(n),x if i&1 else d,x,tg,sd()); ok("chacha20-poly1305",rc==0 and x.raw[:n]==ct and tg.raw==t,n)
    x=ip(ct); rc=L.t_ccp(1,k,nn,u(len(a)),a,u(n),x if i&1 else ct,x,t,sd()); ok("chacha20-poly1305",rc==0 and x.raw[:n]==d,rc)
    bad=bytearray(t); bad[R.randrange(16)]^=1<<R.randrange(8); rc=L.t_ccp(1,k,nn,u(len(a)),a,u(n),ct,x,bytes(bad),sd()); ok("ccp rejects bad tag",rc not in(0,100),rc)
P=2**130-5
def poly(k,m):
    r=int.from_bytes(k[:16],"little")&0x0ffffffc0ffffffc0ffffffc0fffffff; h=0
    for i in range(0,len(m),16): h=(h+int.from_bytes(m[i:i+16]+b"\1","little"))*r%P
    return ((h+int.from_bytes(k[16:],"little"))%2**128).to_bytes(16,"little")
near=0
for i in range(4000):
    # Small r and saturated blocks drive the accumulator next to 2^130 - 5.
    r=R.choice([0,1,2,4,2**96,2**124,R.getrandbits(128)]).to_bytes(16,"little"); s=R.choice([bytes(16),b"\xff"*16,rb(16)])
    m=b"".join(R.choice([b"\xff"*16,bytes(16),bytes([R.randrange(256)])+b"\xff"*15,R.randrange(8).to_bytes(16,"little"),rb(16)]) for _ in range(R.randrange(6)))
    if i%4==0:
        # With r = 1, two blocks sum to exactly P + delta before the final reduction.
        r=(1).to_bytes(16,"little"); first=2**128-1; last=P+R.randrange(-8,4)-2*2**128-first
        m=first.to_bytes(16,"little")+last.to_bytes(16,"little"); near+=1
    k=r+s; tg=b(16); L.t_poly(k,u(len(m)),m,tg,sd()); ok("poly1305 edges",tg.raw==poly(k,m),k.hex(),m.hex())
ok("gcm call order",L.t_gcm_misuse(rb(16))==0)
for i in range(300):
    k=b(rb(8),8); q=k.raw; L.t_par(k,8); ok("des parity",all(bin(c).count("1")%2==1 and c>>1==e>>1 for c,e in zip(k.raw,q))); ok("weak keys",L.t_weak(k)==0)
for h in "0101010101010101 FEFEFEFEFEFEFEFE E0E0E0E0F1F1F1F1 1F1F1F1F0E0E0E0E 011F011F010E010E E0FEE0FEF1FEF1FE".split(): ok("weak keys",L.t_weak(b(bytes.fromhex(h),8))==1)
o=b(9000); ok("rng",L.t_rng(o,u(9000))==0 and len(set(o.raw))==256)
# RSA: textbook signing in Python
def prime(n):
    while True:
        p=R.getrandbits(n)|1|(3<<(n-2))
        if pow(2,p-1,p)==1 and all(pow(a,p-1,p)==1 for a in(3,5,7)): return p
D={"sha1":("06052b0e03021a","3021300906052b0e03021a05000414"),"sha256":("0609608648016503040201","3031300d060960864801650304020105000420"),"sha384":("0609608648016503040202","3041300d060960864801650304020205000430"),"sha512":("0609608648016503040203","3051300d060960864801650304020305000440")}
for bits in (1024,2048):
  for e in (3,65537):
    while True:
        p,q=prime(bits//2),prime(bits//2); N=p*q
        if (p-1)%e and (q-1)%e and N.bit_length()==bits: break
    d=pow(e,-1,(p-1)*(q-1)); ln=bits//8; M=N.to_bytes(ln,"big"); E=e.to_bytes(4,"big"); rc=C.c_int()
    def v(h,s,oid,m=M): return L.t_rsa(u(4),E,u(len(m)),m,oid,u(len(h)),h,u(len(s)),s,C.byref(rc))
    for name,(oid,pre) in D.items():
        h=hashlib.new(name,rb(50)).digest(); oid=bytes.fromhex(oid); T=bytes.fromhex(pre)+h; sign=lambda em: pow(int.from_bytes(em,"big"),d,N).to_bytes(ln,"big")
        s=sign(bytes([0,1])+bytes([255])*(ln-3-len(T))+bytes([0])+T)
        ok("rsa accepts",v(h,s,oid)==1 and rc.value==0,bits,name); ok("rsa accepts",v(h,s,oid,bytes(4)+M)==1)
        ok("rsa rejects",v(bytes([h[0]^1])+h[1:],s,oid)==0); ok("rsa rejects",v(h,s[:-1]+bytes([s[-1]^1]),oid)==0); ok("rsa rejects",v(h,s[:-1],oid)==0)
        ok("rsa rejects",v(h,s,bytes.fromhex(D["sha256" if name!="sha256" else "sha1"][0]))==0)
        g=sign(bytes([0,1])+bytes([255])*8+bytes([0])+T+rb(ln-11-len(T))); ok("rsa rejects",v(h,g,oid)==0,"trailing garbage")
        g=sign(bytes([0,2])+bytes([255])*(ln-3-len(T))+bytes([0])+T); ok("rsa rejects",v(h,g,oid)==0,"block type")
ok("rsa rejects",L.t_rsa(u(1),b"\3",u(4),b"\1\2\3\4",None,u(1),b"x",u(4),b"abcd",C.byref(rc))==-1,"even modulus")
print("seed",sys.argv[3],"all passed:",", ".join(f"{k} {v}" for k,v in cnt.items()))
