/* AUTHORIZED HARDWARE TEST ONLY. Loading into AVA requires restarting AVA.
 * Runs inside navigation process: bugs can crash navigation.
 * Streaming test changes SetTestPattern to 0 only with a <=5s relay lease.
 * No new device opens or direct ioctl calls; AVA resumes its requested pattern.
 * Writes only latest PGM/status in tmpfs; idle when lease expires; explicit disable unloads worker. Not for autostart.
 * ABI is specific to verified 1C firmware 1122 libsunxicamera SHA in report.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <stddef.h>
#ifndef PROBE_DIR
#define PROBE_DIR "/tmp/xiaomi_1c_camera_runtime"
#endif
#define SYMBOL "_ZN9sunxi_cam8SunxiCam13GetImageFrameEPNS_10ImageFrameE"
#define PATTERN_SYMBOL "_ZN9sunxi_cam8SunxiCam14SetTestPatternEi"
#define BYTES (640u * 480u)
typedef struct { uint64_t opaque[3]; int64_t timestamp; uint32_t address; } Frame;
_Static_assert(offsetof(Frame,address)==32,"frame ABI");
_Static_assert(sizeof(Frame)==40,"frame ABI size");
_Static_assert(sizeof(void*)==4,"ARM32 only");
static int (*original)(void*,Frame*);
static pid_t owner;
static pthread_once_t once=PTHREAD_ONCE_INIT, pattern_once=PTHREAD_ONCE_INIT;
static int (*original_pattern)(void*,int);
static _Atomic unsigned pattern_calls,pattern_requested,pattern_effective,pattern_result,live_deadline;
static unsigned monotonic_seconds(void) {
    struct timespec t;
    if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;
    return (unsigned)t.tv_sec;
}
static void resolve_pattern(void) {
    original_pattern=(int (*)(void*,int))dlsym(RTLD_NEXT,PATTERN_SYMBOL);
}
int pattern_intercept(void*,int) __asm__(PATTERN_SYMBOL);
int pattern_intercept(void *camera,int value) {
    int entry_errno=errno;
    pthread_once(&pattern_once,resolve_pattern);
    int effective=value;
    if(getpid()==owner) {
        unsigned now=monotonic_seconds(), deadline=atomic_load(&live_deadline);
        if(now && deadline && now<deadline && value==1)effective=0;
    }
    errno=entry_errno;
    if(!original_pattern)return 0;
    int result=original_pattern(camera,effective), result_errno=errno;
    if(getpid()==owner) {
        atomic_fetch_add(&pattern_calls,1);
        atomic_store(&pattern_requested,(unsigned)value);
        atomic_store(&pattern_effective,(unsigned)effective);
        atomic_store(&pattern_result,(unsigned)result);
    }
    errno=result_errno; return result;
}
static pthread_mutex_t slot_lock=PTHREAD_MUTEX_INITIALIZER;
static unsigned char slot[BYTES];
static unsigned ready, frame_sec, frame_nsec;
static _Atomic unsigned calls,success,valid,copied,saved,errors,requested,resolved;
static _Atomic unsigned width,height,format,count,length,last_address,buffer_type,planes;
static void resolve(void) {
    original=(int (*)(void*,Frame*))dlsym(RTLD_NEXT,SYMBOL);
    atomic_store(&resolved,original?1:2);
}
static uint32_t word(const void *p, unsigned off) {
    uint32_t v; memcpy(&v,(const char*)p+off,4); return v;
}
static int mapping(void *camera,Frame *f) {
    if (!camera || !f || word(camera,4)!=3) return 0;
    void *hal=(void*)(uintptr_t)word(camera,0);
    if (!hal) return 0;
    unsigned n=word(hal,20), w=word(hal,28), h=word(hal,32), fmt=word(hal,36);
    atomic_store(&width,w); atomic_store(&height,h); atomic_store(&format,fmt);
    atomic_store(&count,n); atomic_store(&last_address,f->address);
    unsigned type=word(hal,8), np=word(hal,12);
    atomic_store(&buffer_type,type);atomic_store(&planes,np);
    /* Vendor's multiplanar path stores first mmap at record+0, length at +12.
     * Accept only a single plane containing the complete NV21 image. */
    if ((type==4096 && np!=1) || n<1 || n>8 || w!=640 || h!=480 || fmt!=0x3132564e) return 0;
    const char *records=(void*)(uintptr_t)word(hal,16);
    if (!records || f->address<4096 || f->address>UINT32_MAX-BYTES) return 0;
    for (unsigned i=0;i<n;i++) {
        const char *r=records+i*48;
        if(word(r,0)==f->address) {
            unsigned len=word(r,12); atomic_store(&length,len);
            return len>=460800 && len<=1048576;
        }
    }
    return 0;
}
int intercept(void*,Frame*) __asm__(SYMBOL);
int intercept(void *camera,Frame *frame) {
    int entry_errno=errno;
    pthread_once(&once,resolve);
    errno=entry_errno;
    if(!original) return 0;
    int result=original(camera,frame), original_errno=errno;
    if(getpid()!=owner) {errno=original_errno;return result;}
    atomic_fetch_add(&calls,1);
    if(result==1) {
        atomic_fetch_add(&success,1);
        if(mapping(camera,frame)) {
            atomic_fetch_add(&valid,1);
            if(atomic_load(&requested) && monotonic_seconds()<atomic_load(&live_deadline) && pthread_mutex_trylock(&slot_lock)==0) {
                if(!ready && atomic_exchange(&requested,0)) {
                    /* Copy while original still owns the dequeued buffer. */
                    memcpy(slot,(void*)(uintptr_t)frame->address,BYTES);
                    struct timespec stamp; clock_gettime(CLOCK_MONOTONIC,&stamp);
                    frame_sec=(unsigned)stamp.tv_sec;frame_nsec=(unsigned)stamp.tv_nsec;
                    ready=1; atomic_fetch_add(&copied,1);
                }
                pthread_mutex_unlock(&slot_lock);
            }
        }
    }
    errno=original_errno;
    return result;
}
static int write_all(int fd,const void *data,size_t n) {
    const unsigned char *p=data;
    while(n) { ssize_t k=write(fd,p,n); if(k<0 && errno==EINTR)continue;
        if(k<=0)return -1; p+=k; n-=(size_t)k; }
    return 0;
}
static void status(unsigned tick) {
    unsigned now=monotonic_seconds(), deadline=atomic_load(&live_deadline);
    unsigned remaining=deadline>now?deadline-now:0;
    char b[768];
    int n=snprintf(b,sizeof b,"seconds=%u resolved=%u calls=%u success=%u valid=%u copied=%u saved=%u errors=%u width=%u height=%u format=%08x buffers=%u length=%u address=%08x type=%u planes=%u pattern_calls=%u pattern_requested=%u pattern_effective=%u pattern_result=%u live_remaining=%u\n",
        tick,atomic_load(&resolved),atomic_load(&calls),atomic_load(&success),atomic_load(&valid),
        atomic_load(&copied),atomic_load(&saved),atomic_load(&errors),atomic_load(&width),
        atomic_load(&height),atomic_load(&format),atomic_load(&count),atomic_load(&length),atomic_load(&last_address),atomic_load(&buffer_type),atomic_load(&planes),atomic_load(&pattern_calls),atomic_load(&pattern_requested),atomic_load(&pattern_effective),atomic_load(&pattern_result),
        remaining);
    int fd=open(PROBE_DIR "/status.tmp",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW|O_CLOEXEC,0600);
    if(fd>=0){if(write_all(fd,b,(size_t)n))atomic_fetch_add(&errors,1);close(fd);rename(PROBE_DIR "/status.tmp",PROBE_DIR "/status");}
}
static unsigned lease(void) {
    char b[32]={0}; unsigned value=0;
    int fd=open(PROBE_DIR "/lease",O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK);
    if(fd<0)return 0;
    ssize_t n=read(fd,b,sizeof b-1);close(fd);
    if(n>0 && sscanf(b,"%u",&value)==1)return value;
    return 0;
}
static void *worker(void *unused) {
    (void)unused;
    unsigned start=monotonic_seconds(), last_status=0;
    while(1) {
        unsigned now=monotonic_seconds();
        if(!now || access(PROBE_DIR "/disable",F_OK)==0)break;
        unsigned renewed=lease();
        unsigned active=renewed && renewed<=now && now-renewed<5;
        atomic_store(&live_deadline,active?renewed+5:0);
        if(!active)atomic_store(&requested,0);
        pthread_mutex_lock(&slot_lock);
        if(ready) {
            int fd=open(PROBE_DIR "/latest.tmp",O_WRONLY|O_CREAT|O_TRUNC|O_NOFOLLOW|O_CLOEXEC,0600);
            char header[100];
            int n=snprintf(header,sizeof header,"P5\n# %u %u %u\n640 480\n255\n",atomic_load(&copied),frame_sec,frame_nsec);
            int ok=fd>=0 && write_all(fd,header,(size_t)n)==0 && write_all(fd,slot,BYTES)==0;
            if(fd>=0 && close(fd)!=0)ok=0;
            if(ok && rename(PROBE_DIR "/latest.tmp",PROBE_DIR "/latest.pgm")==0)atomic_fetch_add(&saved,1);
            else atomic_fetch_add(&errors,1);
            ready=0;
        }
        pthread_mutex_unlock(&slot_lock);
        /* Re-arm promptly; the original camera supplies approximately 10 fps. */
        if(active)atomic_store(&requested,1);
        if(now!=last_status){status(now-start);last_status=now;}
        struct timespec t={0,10000000};nanosleep(&t,NULL);
    }
    atomic_store(&requested,0);atomic_store(&live_deadline,0);status(monotonic_seconds()-start);return NULL;
}
__attribute__((constructor)) static void start(void) {
    char executable[256];
    ssize_t n=readlink("/proc/self/exe",executable,sizeof(executable)-1);
    if(n<0)return;
    executable[n]=0;
    if(strcmp(executable,"/usr/bin/ava") && strcmp(executable,PROBE_DIR "/mock_main"))return;
    owner=getpid();
    pthread_t t;
    if(pthread_create(&t,NULL,worker,NULL)==0)pthread_detach(t);
    else atomic_fetch_add(&errors,1);
}
