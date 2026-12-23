/* Byte-array entry points into the kernel crypto table, for compare_openssl.py. */
/* Includes the adapter itself, to reach its static Poly1305 functions. */
#include "libkern/crypto/bearssl_crypto.c"
#include <libkern/crypto/register_crypto.h>
#include <corecrypto/ccmode.h>
#include <corecrypto/cchmac.h>
#include <stdlib.h>
#include <string.h>
#define EX __declspec(dllexport)
typedef unsigned long long u64; typedef unsigned char u8;
extern crypto_functions_t g_crypto_funcs; void bearssl_crypto_register(void);
#define F g_crypto_funcs
EX void t_init(void){ bearssl_crypto_register(); }
static _Alignas(16) u8 A[8192], T[64];
static u64 next(u64 left,unsigned*sd){ if(!*sd) return left; *sd=*sd*1103515245u+12345u; u64 n=(*sd>>16)%70; return n<left?n:left; }
static const struct ccdigest_info*di(int w){ return w==0?F->ccmd5_di:w==1?F->ccsha1_di:w==2?F->ccsha256_di:w==3?F->ccsha384_di:F->ccsha512_di; }
EX int t_hash(int w,u64 n,const u8*d,unsigned sd,u8*o){ const struct ccdigest_info*i=di(w); F->ccdigest_init_fn(i,(void*)A); while(n){u64 k=next(n,&sd); F->ccdigest_update_fn(i,(void*)A,k,d); d+=k;n-=k;} i->final(i,(void*)A,o); return (int)i->output_size; }
EX int t_hash1(int w,u64 n,const u8*d,u8*o){ F->ccdigest_fn(di(w),n,d,o); return 0; }
EX int t_hmac(int w,u64 kn,const u8*k,u64 n,const u8*d,unsigned sd,u8*o){ const struct ccdigest_info*i=di(w); F->cchmac_init_fn(i,(void*)A,kn,k); while(n){u64 c=next(n,&sd); F->cchmac_update_fn(i,(void*)A,c,d); d+=c;n-=c;} F->cchmac_final_fn(i,(void*)A,o); return (int)i->output_size; }
static const struct ccmode_cbc*cb(int m){ return m==0?F->ccaes_cbc_encrypt:m==1?F->ccaes_cbc_decrypt:m==2?F->cctdes_cbc_encrypt:F->cctdes_cbc_decrypt; }
EX int t_cbc(int m,u64 kn,const u8*k,const u8*iv,u64 n,const u8*in,u8*out,unsigned sd){ const struct ccmode_cbc*c=cb(m); int r=cccbc_init(c,(void*)A,kn,k); if(r)return r; cccbc_set_iv(c,(void*)T,iv); u64 b=n/c->block_size; while(b){u64 q=next(b,&sd); r|=cccbc_update(c,(void*)A,(void*)T,q,in,out); in+=q*c->block_size; out+=q*c->block_size; b-=q;} return r; }
EX u64 t_cts(int dec,u64 kn,const u8*k,const u8*iv,u64 n,const u8*in,u8*out){ const struct ccmode_cbc*c=cb(dec); cccbc_init(c,(void*)A,kn,k); cccbc_set_iv(c,(void*)T,iv); return (dec?F->ccpad_cts3_decrypt_fn:F->ccpad_cts3_encrypt_fn)(c,(void*)A,(void*)T,n,in,out); }
EX int t_ecb(int m,u64 kn,const u8*k,u64 n,const u8*in,u8*out){ const struct ccmode_ecb*c=m==0?F->ccdes_ecb_encrypt:m==1?F->ccdes_ecb_decrypt:m==2?F->cctdes_ecb_encrypt:F->cctdes_ecb_decrypt; int r=c->init(c,(void*)A,kn,k); if(r)return r; return c->ecb((void*)A,n/8,in,out); }
EX int t_xts(int dec,u64 kn,const u8*k1,const u8*k2,const u8*iv,u64 n,const u8*in,u8*out,unsigned sd){ const struct ccmode_xts*c=dec?F->ccaes_xts_decrypt:F->ccaes_xts_encrypt; int r=c->init(c,(void*)A,kn,k1,k2); if(r)return r; c->set_tweak((void*)A,(void*)T,iv); u64 b=n/16; while(b){u64 q=next(b,&sd); c->xts((void*)A,(void*)T,q,in,out); in+=q*16;out+=q*16;b-=q;} return 0; }
/* mode 0 set_iv; 1 init_with_iv; 2 init_with_iv + reset + inc_iv (iv returned) ; ctx reused once first to test reset */
EX int t_gcm(int dec,int mode,u64 kn,const u8*k,u64 ivn,u8*iv,u64 an,const u8*a,u64 n,const u8*in,u8*out,u64 tn,u8*tag,unsigned sd){ const struct ccmode_gcm*c=dec?F->ccaes_gcm_decrypt:F->ccaes_gcm_encrypt; int r; u8 junk[40]={1},jt[16];
 if(mode==0){ r=ccgcm_init(c,(void*)A,kn,k); if(r)return r; r|=ccgcm_set_iv(c,(void*)A,16,junk); r|=ccgcm_gmac(c,(void*)A,7,junk); r|=ccgcm_update(c,(void*)A,33,junk,junk); ccgcm_finalize(c,(void*)A,16,jt); r|=ccgcm_reset(c,(void*)A); r|=ccgcm_set_iv(c,(void*)A,ivn,iv);} 
 else { r=F->ccgcm_init_with_iv_fn(c,(void*)A,kn,k,iv); if(r)return r; if(mode==2){ r|=ccgcm_reset(c,(void*)A); r|=F->ccgcm_inc_iv_fn(c,(void*)A,iv);} }
 while(an){u64 q=next(an,&sd); r|=ccgcm_gmac(c,(void*)A,q,a); a+=q;an-=q;} while(n){u64 q=next(n,&sd); r|=ccgcm_update(c,(void*)A,q,in,out); in+=q;out+=q;n-=q;} if(r)return 100; return ccgcm_finalize(c,(void*)A,tn,tag); }
EX int t_gcm_misuse(const u8*k){ const struct ccmode_gcm*c=F->ccaes_gcm_encrypt; u8 iv[12]={0},b[16]={0}; int bad=0; ccgcm_init(c,(void*)A,16,k);
 bad|=(ccgcm_update(c,(void*)A,16,b,b)==0)<<0; bad|=(F->ccgcm_inc_iv_fn(c,(void*)A,iv)==0)<<1; ccgcm_set_iv(c,(void*)A,12,iv); bad|=(ccgcm_set_iv(c,(void*)A,12,iv)==0)<<2; ccgcm_update(c,(void*)A,16,b,b); bad|=(ccgcm_gmac(c,(void*)A,16,b)==0)<<3; ccgcm_finalize(c,(void*)A,16,b); bad|=(ccgcm_update(c,(void*)A,16,b,b)==0)<<4;
 F->ccgcm_init_with_iv_fn(c,(void*)A,16,k,iv); ccgcm_reset(c,(void*)A); bad|=(ccgcm_set_iv(c,(void*)A,12,iv)==0)<<5; bad|=(ccgcm_init(c,(void*)A,17,k)==0)<<6; bad|=(ccgcm_set_iv(c,(void*)A,0,iv)==0)<<7; return bad; }
EX int t_ccp(int dec,const u8*k,const u8*nonce,u64 an,const u8*a,u64 n,const u8*in,u8*out,u8*tag,unsigned sd){ ccchacha20poly1305_fns_t c=F->ccchacha20poly1305_fns; void*i=(void*)c->info(); ccchacha20poly1305_ctx x; u8 j[80]={2},jt[16]; int r=c->init(i,&x,k); r|=c->setnonce(i,&x,j); r|=c->aad(i,&x,5,j); r|=c->encrypt(i,&x,77,j,j); r|=c->finalize(i,&x,jt); r|=c->reset(i,&x); r|=c->setnonce(i,&x,nonce);
 while(an){u64 q=next(an,&sd); r|=c->aad(i,&x,q,a); a+=q;an-=q;} while(n){u64 q=next(n,&sd); r|=(dec?c->decrypt:c->encrypt)(i,&x,q,in,out); in+=q;out+=q;n-=q;} if(r)return 100; return dec?c->verify(i,&x,tag):c->finalize(i,&x,tag); }
#include <corecrypto/ccrsa.h>
#include <libkern/crypto/rsa.h>
EX int t_rsa(u64 en,const u8*e,u64 mn,const u8*m,const u8*oid,u64 dn,const u8*d,u64 sn,const u8*s,int*rc){ static rsa_pub_ctx p; bool v=1; memset(&p,0,sizeof p); ccrsa_ctx_n(p.key)=ccn_nof(RSA_MAX_KEY_BITSIZE); int r=F->ccrsa_make_pub_fn(p.key,en,e,mn,m); if(r)return -1; *rc=F->ccrsa_verify_pkcs1v15_fn(p.key,oid,dn,d,sn,s,&v); return v; }
EX int t_weak(u8*k){return F->ccdes_key_is_weak_fn(k,8);} EX void t_par(u8*k,int n){F->ccdes_key_set_odd_parity_fn(k,n);}
EX int t_rng(u8*o,u64 n){int e=5; struct ccrng_state*s=F->ccrng_fn(&e); return e|ccrng_generate(s,n,o);}
#include <libkern/crypto/aes.h>
#include <libkern/crypto/aesxts.h>
#include <libkern/crypto/des.h>
EX int t_sizes(void){ des_ecb_key_schedule d; des3_ecb_key_schedule d3; symmetric_xts x; int b=0; b|=(F->ccaes_cbc_encrypt->size>sizeof(aes_encrypt_ctx)); b|=(F->ccaes_cbc_decrypt->size>sizeof(aes_decrypt_ctx))<<1; b|=(F->ccaes_xts_encrypt->size>sizeof x.enc)<<2; b|=(F->ccdes_ecb_encrypt->size>sizeof d.enc)<<3; b|=(F->cctdes_ecb_encrypt->size>sizeof d3.enc)<<4; return b; }
EX void t_poly(const u8*k,u64 n,const u8*m,u8*tag,unsigned sd){ ccpoly1305_ctx p; poly1305_init(&p,k); while(n){u64 q=next(n,&sd); poly1305_update(&p,m,q); m+=q;n-=q;} poly1305_tag(&p,tag); }
