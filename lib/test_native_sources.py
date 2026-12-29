"""Fixed native examples. The runner never reads program text from a recipe."""

# The executable itself reports loaded images, including those in the dyld
# shared cache. Keep stdout independent for the declarative expectations.
IMAGES = r"""
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <assert.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
static void images(void) {
    for (uint32_t i=0; i<_dyld_image_count(); ++i)
        fprintf(stderr, "image=%s\n", _dyld_get_image_name(i));
}
#else
#include <link.h>
static int report(struct dl_phdr_info *info, size_t size, void *data) {
    fprintf(stderr, "image=%s\n", info->dlpi_name);
    return 0;
}
static void images(void) { dl_iterate_phdr(report, NULL); }
#endif
"""

XML = r"""
#include <expat.h>
static char events[32];
static void XMLCALL start(void *ctx, const char *name, const char **attr) {
    if (!strcmp(name, "a"))
        assert(attr[0] && !strcmp(attr[0],"id") && !strcmp(attr[1],"7") && !attr[2]);
    else assert(!strcmp(name,"b") && !attr[0]);
    strcat(events, name);
}
static void XMLCALL end(void *ctx, const char *name) {
    strcat(events, "/");
    strcat(events, name);
}
static void parse(int chunk) {
    const char data[] = "<a id='7'><b/></a>";
    XML_Parser p = XML_ParserCreate(NULL);
    assert(p);
    XML_SetElementHandler(p, start, end);
    events[0] = 0;
    for (int i=0; i<sizeof(data)-1; i+=chunk)
        assert(XML_Parse(p,data+i,chunk,0)==XML_STATUS_OK);
    assert(XML_Parse(p,"",0,1)==XML_STATUS_OK && !strcmp(events,"ab/b/a"));
    XML_ParserFree(p);
}
static void test(void) {
    parse(strlen("<a id='7'><b/></a>"));
#ifdef EXTENDED
    parse(1);
    XML_Parser p = XML_ParserCreate(NULL);
    assert(p && XML_Parse(p,"<a>\n</b>",8,1)==XML_STATUS_ERROR);
    assert(XML_GetErrorCode(p)==XML_ERROR_TAG_MISMATCH);
    assert(XML_GetCurrentLineNumber(p)==2 && XML_GetCurrentColumnNumber(p)==2);
    XML_ParserFree(p);
#endif
}
"""

EVENT = r"""
#include <event2/event.h>
#include <sys/socket.h>
#include <unistd.h>
static int calls;
static void ready(evutil_socket_t fd, short what, void *arg) {
#ifdef EXTENDED
    char c;
    assert(what==EV_READ && read(fd,&c,1)==1 && c=='K');
#else
    assert(what==EV_TIMEOUT);
#endif
    ++calls;
}
static void test(void) {
    struct event_base *base=event_base_new();
    assert(base);
#ifdef EXTENDED
    int pair[2];
    assert(!socketpair(AF_UNIX,SOCK_STREAM,0,pair));
    struct event *e=event_new(base,pair[0],EV_READ,ready,NULL);
    assert(e && !event_add(e,NULL) && write(pair[1],"K",1)==1);
#else
    struct timeval tv={0,1000};
    struct event *e=evtimer_new(base,ready,NULL);
    assert(e && !evtimer_add(e,&tv));
#endif
    assert(event_base_dispatch(base)==1 && calls==1);
    event_free(e);
    event_base_free(base);
#ifdef EXTENDED
    assert(!close(pair[0]) && !close(pair[1]));
#endif
}
"""

FFI = r"""
#include <ffi.h>
typedef struct { double x; int y; } Pair;
static Pair mix(int a, double b) { return (Pair){b+a,a-2}; }
static int add(int a, int b) { return a+b; }
static void test(void) {
    ffi_cif cif;
    int a=5, b=7;
    double d=0.25;
#ifdef EXTENDED
    ffi_type *fields[]={&ffi_type_double,&ffi_type_sint,NULL};
    ffi_type result={0,0,FFI_TYPE_STRUCT,fields};
    ffi_type *types[]={&ffi_type_sint,&ffi_type_double};
    void *args[]={&a,&d};
    Pair out, want=mix(a,d);
    assert(ffi_prep_cif(&cif,FFI_DEFAULT_ABI,2,&result,types)==FFI_OK);
    ffi_call(&cif,FFI_FN(mix),&out,args);
    assert(out.x==want.x && out.y==want.y);
#else
    ffi_type *types[]={&ffi_type_sint,&ffi_type_sint};
    void *args[]={&a,&b};
    ffi_arg out=0;
    assert(ffi_prep_cif(&cif,FFI_DEFAULT_ABI,2,&ffi_type_sint,types)==FFI_OK);
    ffi_call(&cif,FFI_FN(add),&out,args);
    assert(out==12);
#endif
}
"""

PCRE = r"""
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
static void test(void) {
    int err;
    PCRE2_SIZE offset, want[]={1,4,2,4}, size=0;
    pcre2_code *code=pcre2_compile((PCRE2_SPTR)"a(b+)",PCRE2_ZERO_TERMINATED,0,&err,&offset,NULL);
    assert(code);
    pcre2_match_data *m=pcre2_match_data_create_from_pattern(code,NULL);
    assert(m);
    assert(pcre2_match(code,(PCRE2_SPTR)"aaa",3,0,0,m,NULL)==PCRE2_ERROR_NOMATCH);
    assert(pcre2_match(code,(PCRE2_SPTR)"xabb",4,0,PCRE2_NO_JIT,m,NULL)==2);
    assert(!memcmp(pcre2_get_ovector_pointer(m),want,sizeof want));
#ifdef EXTENDED
    assert(!pcre2_jit_compile(code,PCRE2_JIT_COMPLETE));
    assert(!pcre2_pattern_info(code,PCRE2_INFO_JITSIZE,&size) && size>0);
    assert(pcre2_jit_match(code,(PCRE2_SPTR)"xabb",4,0,0,m,NULL)==2);
    assert(!memcmp(pcre2_get_ovector_pointer(m),want,sizeof want));
#endif
    pcre2_match_data_free(m);
    pcre2_code_free(code);
}
"""

UNICODE = r"""
#include <utf8proc.h>
static void test(void) {
#ifdef EXTENDED
    utf8proc_int32_t c;
    assert(!utf8proc_grapheme_break('e',0x301) && utf8proc_grapheme_break(0x301,'a'));
    assert(utf8proc_iterate((const unsigned char*)"\xc0\xaf",2,&c)==UTF8PROC_ERROR_INVALIDUTF8);
#else
    unsigned char *s=utf8proc_NFC((const unsigned char*)"e\xcc\x81");
    assert(s && !strcmp((char*)s,"\xc3\xa9"));
    free(s);
#endif
}
"""

GLIB = r"""
#include <glib-object.h>
static int calls;
static void signal_seen(GObject *o, gpointer data) {
    ++calls;
    g_main_loop_quit(data);
}
static gboolean emit(gpointer data) {
    g_signal_emit_by_name(data,"probe");
    return G_SOURCE_REMOVE;
}
static void test(void) {
    GMainLoop *loop=g_main_loop_new(NULL,FALSE);
    GObject *o=g_object_new(G_TYPE_OBJECT,NULL);
    assert(g_signal_new("probe",G_TYPE_OBJECT,G_SIGNAL_RUN_LAST,0,NULL,NULL,NULL,G_TYPE_NONE,0));
    assert(g_signal_connect(o,"probe",G_CALLBACK(signal_seen),loop));
    assert(g_idle_add(emit,o));
    g_main_loop_run(loop);
    assert(calls==1 && !g_main_loop_is_running(loop));
    g_object_unref(o);
    g_main_loop_unref(loop);
}
"""

HASH = r"""
#include <glib.h>
static void test(void) {
    const char *key="\xed\x95\x9c";
    GHashTable *t=g_hash_table_new_full(g_str_hash,g_str_equal,g_free,NULL);
    assert(g_hash_table_insert(t,g_strdup(key),"ok"));
    assert(!strcmp(g_hash_table_lookup(t,key),"ok"));
    assert(g_hash_table_remove(t,key) && !g_hash_table_contains(t,key));
    g_hash_table_destroy(t);
}
"""

ZLIB = r"""
#include <zlib.h>
static unsigned char raw[]="Kervlo\0fixed input\n", data[256], out[256];
#ifdef EXTENDED
static void stream(size_t n, int complete) {
    z_stream z={0};
    assert(inflateInit(&z)==Z_OK);
    z.next_out=out;
    z.avail_out=sizeof out;
    int rc=Z_OK;
    for (size_t i=0; i<n; i++) {
        z.next_in=data+i;
        z.avail_in=1;
        rc=inflate(&z,Z_NO_FLUSH);
        assert(rc==((complete && i+1==n)?Z_STREAM_END:Z_OK) && !z.avail_in);
    }
    if (!complete) assert(inflate(&z,Z_FINISH)==Z_BUF_ERROR);
    else assert(z.total_out==sizeof raw && !memcmp(raw,out,sizeof raw));
    assert(inflateEnd(&z)==Z_OK);
}
#endif
static void test(void) {
    uLongf n=sizeof data, m=sizeof out;
    assert(compress(data,&n,raw,sizeof raw)==Z_OK);
#ifdef EXTENDED
    stream(n,1);
    stream(n-1,0);
#else
    assert(uncompress(out,&m,data,n)==Z_OK && m==sizeof raw && !memcmp(raw,out,m));
#endif
}
"""

ZSTD = r"""
#include <zstd.h>
static unsigned char raw[]="Kervlo\0fixed input\n", data[256], out[256];
#ifdef EXTENDED
static void stream(size_t n, int complete) {
    ZSTD_DStream *s=ZSTD_createDStream();
    assert(s && !ZSTD_isError(ZSTD_initDStream(s)));
    ZSTD_outBuffer dest={out,sizeof out,0};
    for (size_t i=0; i<n; i++) {
        ZSTD_inBuffer in={data+i,1,0};
        size_t more=ZSTD_decompressStream(s,&dest,&in);
        assert(!ZSTD_isError(more) && in.pos==1);
        assert((more==0)==(complete && i+1==n));
    }
    if (complete) assert(dest.pos==sizeof raw && !memcmp(raw,out,sizeof raw));
    assert(!ZSTD_isError(ZSTD_freeDStream(s)));
}
#endif
static void test(void) {
    size_t n=ZSTD_compress(data,sizeof data,raw,sizeof raw,1);
    assert(!ZSTD_isError(n));
#ifdef EXTENDED
    stream(n,1);
    stream(n-1,0);
#else
    assert(ZSTD_decompress(out,sizeof out,data,n)==sizeof raw && !memcmp(raw,out,sizeof raw));
#endif
}
"""

LUA = r"""
#include <lua.h>
#include <lualib.h>
#include <lauxlib.h>
static void test(void) {
    lua_State *L=luaL_newstate();
    assert(L);
    luaL_openlibs(L);
    lua_getglobal(L,"package");
    lua_getfield(L,-1,"path");
    assert(!strcmp(lua_tostring(L,-1),getenv("EXPECTED_PATH")));
    lua_getfield(L,-2,"cpath");
    assert(!strcmp(lua_tostring(L,-1),getenv("EXPECTED_CPATH")));
    assert(luaL_dostring(L,"return 6*7")==LUA_OK && lua_tointeger(L,-1)==42);
    lua_close(L);
}
"""

DIGEST = r"""
#include <openssl/evp.h>
static void test(void) {
    unsigned char out[32];
    unsigned int n;
    assert(EVP_Digest("abc",3,out,&n,EVP_sha256(),NULL) && n==32);
    assert(!memcmp(out,"\xba\x78\x16\xbf\x8f\x01\xcf\xea\x41\x41\x40\xde\x5d\xae\x22\x23"
                       "\xb0\x03\x61\xa3\x96\x17\x7a\x9c\xb4\x10\xff\x61\xf2\x00\x15\xad",32));
}
"""

# Generate an ephemeral self-signed leaf in memory. Both clients see exactly
# the same peer, only one of their empty stores receives its trust anchor.
TLS = r"""
#include <openssl/ssl.h>
#include <openssl/err.h>
static void exchange(SSL_CTX *server, X509 *cert, int trust) {
    ERR_clear_error();
    SSL_CTX *client=SSL_CTX_new(TLS_client_method());
    assert(client);
    SSL_CTX_set_verify(client,SSL_VERIFY_PEER,NULL);
    if (trust) assert(X509_STORE_add_cert(SSL_CTX_get_cert_store(client),cert));
    SSL *c=SSL_new(client), *s=SSL_new(server);
    BIO *a,*b;
    assert(c && s && BIO_new_bio_pair(&a,0,&b,0)==1);
    SSL_set_bio(c,a,a);
    SSL_set_bio(s,b,b);
    int rejected=0;
    for (int i=0; i<16; ++i) {
        if (!SSL_is_init_finished(c)) {
            int rc=SSL_connect(c);
            if (rc!=1) {
                int err=SSL_get_error(c,rc);
                if (!trust && err==SSL_ERROR_SSL) {
                    assert(SSL_get_verify_result(c)==X509_V_ERR_DEPTH_ZERO_SELF_SIGNED_CERT);
                    rejected=1;
                    break;
                }
                assert(err==SSL_ERROR_WANT_READ);
            }
        }
        if (!SSL_is_init_finished(s)) {
            int rc=SSL_accept(s);
            assert(rc==1 || SSL_get_error(s,rc)==SSL_ERROR_WANT_READ);
        }
        if (SSL_is_init_finished(c) && SSL_is_init_finished(s)) break;
    }
    if (trust) {
        char data[2];
        assert(SSL_is_init_finished(c) && SSL_is_init_finished(s) && SSL_get_verify_result(c)==X509_V_OK);
        assert(SSL_write(c,"ok",2)==2 && SSL_read(s,data,2)==2 && !memcmp(data,"ok",2));
    } else assert(rejected && !SSL_is_init_finished(c));
    SSL_free(c);
    SSL_free(s);
    SSL_CTX_free(client);
}
static void test(void) {
    EVP_PKEY *key=EVP_PKEY_Q_keygen(NULL,NULL,"EC","prime256v1");
    X509 *cert=X509_new();
    assert(key && cert && X509_set_version(cert,2));
    assert(ASN1_INTEGER_set(X509_get_serialNumber(cert),1));
    assert(X509_gmtime_adj(X509_getm_notBefore(cert),-60));
    assert(X509_gmtime_adj(X509_getm_notAfter(cert),3600));
    X509_NAME *name=X509_get_subject_name(cert);
    assert(X509_NAME_add_entry_by_txt(name,"CN",MBSTRING_ASC,(unsigned char*)"localhost",-1,-1,0));
    assert(X509_set_issuer_name(cert,name) && X509_set_pubkey(cert,key));
    assert(X509_sign(cert,key,EVP_sha256())>0);
    SSL_CTX *server=SSL_CTX_new(TLS_server_method());
    assert(server && SSL_CTX_use_certificate(server,cert) && SSL_CTX_use_PrivateKey(server,key));
    exchange(server,cert,1);
    exchange(server,cert,0);
    SSL_CTX_free(server);
    X509_free(cert);
    EVP_PKEY_free(key);
}
"""

SSH = r"""
#include <libssh2.h>
#ifdef EXTENDED
#include <libssh2_sftp.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>
static void transfer(LIBSSH2_SESSION *s) {
    int fd=socket(AF_INET,SOCK_STREAM,0);
    struct sockaddr_in addr={0};
    addr.sin_family=AF_INET;
    addr.sin_port=htons(atoi(getenv("PORT")));
    assert(fd>=0 && inet_pton(AF_INET,getenv("HOST"),&addr.sin_addr)==1);
    assert(!connect(fd,(struct sockaddr*)&addr,sizeof addr));
    assert(!libssh2_session_handshake(s,fd));
    const unsigned char *hash=(const unsigned char*)libssh2_hostkey_hash(s,LIBSSH2_HOSTKEY_HASH_SHA256);
    char hex[65];
    assert(hash);
    for (int i=0;i<32;i++) snprintf(hex+2*i,3,"%02x",hash[i]);
    assert(!strcmp(hex,getenv("FINGERPRINT")));
    assert(!libssh2_userauth_publickey_fromfile(s,getenv("ACCOUNT"),NULL,getenv("IDENTITY"),NULL));
    LIBSSH2_SFTP *fs=libssh2_sftp_init(s);
    const char *path=getenv("REMOTE");
    assert(fs);
    FILE *marker=fopen("pending","wx");
    assert(marker && !fclose(marker));
    LIBSSH2_SFTP_HANDLE *file=libssh2_sftp_open(fs,path,
        LIBSSH2_FXF_READ|LIBSSH2_FXF_WRITE|LIBSSH2_FXF_CREAT|LIBSSH2_FXF_EXCL,0600);
    /* Use an anonymous open file on the dedicated POSIX server. */
    assert(file && !libssh2_sftp_unlink(fs,path) && !unlink("pending"));
    const char data[]="Kervlo\0SFTP";
    char copy[sizeof data+1];
    assert(libssh2_sftp_write(file,data,sizeof data)==sizeof data);
    libssh2_sftp_seek64(file,0);
    assert(libssh2_sftp_read(file,copy,sizeof copy)==sizeof data && !memcmp(copy,data,sizeof data));
    assert(libssh2_sftp_read(file,copy,1)==0);
    assert(!libssh2_sftp_close(file) && !libssh2_sftp_shutdown(fs));
    assert(!libssh2_session_disconnect(s,"done") && !close(fd));
}
#endif
static void test(void) {
    assert(!libssh2_init(0));
    LIBSSH2_SESSION *s=libssh2_session_init();
    assert(s);
    libssh2_session_set_blocking(s,1);
    libssh2_session_set_timeout(s,5000);
    assert(libssh2_session_get_blocking(s)==1 && libssh2_session_get_timeout(s)==5000);
#ifdef EXTENDED
    transfer(s);
#endif
    assert(!libssh2_session_free(s));
    libssh2_exit();
}
"""

CURL = r"""
#include <curl/curl.h>
static void test(void) {
    assert(curl_global_init(CURL_GLOBAL_DEFAULT)==CURLE_OK);
#ifdef EXTENDED
    CURL *c=curl_easy_init();
    assert(c);
    assert(!curl_easy_setopt(c,CURLOPT_PROXY,""));
    assert(!curl_easy_setopt(c,CURLOPT_FOLLOWLOCATION,0L));
    assert(!curl_easy_setopt(c,CURLOPT_PROTOCOLS_STR,"https"));
    assert(!curl_easy_setopt(c,CURLOPT_URL,getenv("URL")));
    assert(!curl_easy_setopt(c,CURLOPT_CAINFO,getenv("CERTIFICATE")));
    assert(!curl_easy_setopt(c,CURLOPT_SSL_VERIFYPEER,1L));
    assert(!curl_easy_setopt(c,CURLOPT_SSL_VERIFYHOST,2L));
    assert(!curl_easy_perform(c));
    long code, verify;
    assert(!curl_easy_getinfo(c,CURLINFO_RESPONSE_CODE,&code) && code==200);
    assert(!curl_easy_getinfo(c,CURLINFO_SSL_VERIFYRESULT,&verify) && !verify);
    curl_easy_cleanup(c);
#else
    CURLU *u=curl_url();
    char *value=NULL;
    assert(u && !curl_url_set(u,CURLUPART_URL,"https://example.invalid/one",0));
    assert(!curl_url_get(u,CURLUPART_HOST,&value,0) && !strcmp(value,"example.invalid"));
    curl_free(value);
    assert(!curl_url_set(u,CURLUPART_PATH,"/two",0));
    assert(!curl_url_get(u,CURLUPART_URL,&value,0) && !strcmp(value,"https://example.invalid/two"));
    curl_free(value);
    curl_url_cleanup(u);
#endif
    curl_global_cleanup();
}
"""

CURSES = r"""
#include <locale.h>
#include <curses.h>
#include <term.h>
static void verify_cap(const char *name) {
    const unsigned char *value = (const unsigned char *)tigetstr(name);
    const char *expected = getenv("EXPECTED_CAP");
    const char *digits = "0123456789abcdef";
    assert(value && value != (const unsigned char *)-1 && *value && expected);
    assert(strlen(expected) == 2 * strlen((const char *)value));
    for (; *value; ++value) {
        assert(*expected++ == digits[*value >> 4]);
        assert(*expected++ == digits[*value & 15]);
    }
}
static void test(void) {
#ifdef EXTENDED
    assert(setlocale(LC_CTYPE,"") && initscr());
    verify_cap("clear");
    assert(mvaddwstr(0,0,L"\u754c")==OK && refresh()==OK);
    assert(getcury(stdscr)==0 && getcurx(stdscr)==2);
    assert(endwin()==OK);
#else
    int status=0;
    use_env(FALSE);
    if (setupterm(NULL,1,&status)==ERR) exit(77);
    assert(status==1 && tigetnum("cols")>0);
    assert(getenv("EXPECTED_COLS") && tigetnum("cols")==atoi(getenv("EXPECTED_COLS")));
    verify_cap("cup");
    assert(del_curterm(cur_term)==OK);
#endif
}
"""

DEBUG = """#include <stdio.h>
#include <unistd.h>
static int next_value(int n) {
    return n+2;
}
static int callee(int value) {
    value=next_value(value);
    return value;
}
static int caller(void) {
    int result=callee(7);
    return result;
}
#ifdef __linux__
#include <errno.h>
#include <limits.h>
#include <stdlib.h>
#include <sys/prctl.h>
static void allow_debugger(const char *arg) {
    char *end;
    errno=0;
    long pid=strtol(arg,&end,10);
    if (errno || pid<=1 || pid>INT_MAX || *end) _exit(3);
    if (prctl(PR_SET_PTRACER,pid,0L,0L,0L))
        _exit(errno==EPERM || errno==EACCES ? 4 : 5);
}
#endif
static void wait_point(void) {
    FILE *f=fopen("ready","wx");
    if (!f || fclose(f)) _exit(2);
    while (access("continue",F_OK)) usleep(10000);
}
int main(int argc, char **argv) {
#ifdef __linux__
    if (argc==3) allow_debugger(argv[2]);
#endif
    if (argc>1) wait_point();
#ifdef __linux__
    if (argc==3 && prctl(PR_SET_PTRACER,0L,0L,0L,0L)) _exit(6);
#endif
    return caller()!=9;
}
"""
