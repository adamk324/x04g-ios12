/* Host stand-ins for the two kernel functions the adapter needs. */
#include <libkern/crypto/register_crypto.h>
#include <stdlib.h>
crypto_functions_t g_crypto_funcs;
int register_crypto_functions(const crypto_functions_t f){ g_crypto_funcs=f; return 0; }
void read_random(void*b,unsigned n){ unsigned char*p=b; while(n--) *p++=(unsigned char)rand(); }
