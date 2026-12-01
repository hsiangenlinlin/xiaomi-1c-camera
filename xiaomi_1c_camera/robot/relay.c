/* AUTHORIZED CAMERA STREAM: reads latest tmpfs image, renews a five-second
 * test-pattern lease, writes frames to SSH stdout. No device access.
 * Backpressure blocks only this separate process; lease then expires.
 * Explicit duration 1..86400 seconds required. Not for autostart. */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <dlfcn.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#define D "/tmp/xiaomi_1c_camera_runtime"
static unsigned now(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;return (unsigned)t.tv_sec;}
static int write_all(int fd,const void *data,size_t n){const char *p=data;while(n){ssize_t k=write(fd,p,n);if(k<0&&errno==EINTR)continue;if(k<=0)return -1;p+=k;n-=k;}return 0;}
static int renew(unsigned t){
 char b[32];int n=snprintf(b,sizeof b,"%u\n",t);
 int fd=open(D "/lease.tmp",O_CREAT|O_WRONLY|O_TRUNC|O_NOFOLLOW,0600);
 if(fd<0)return -1;
 int r=write_all(fd,b,(size_t)n);if(close(fd))r=-1;
 if(r==0)r=rename(D "/lease.tmp",D "/lease");return r;
}
int main(int argc,char **argv){
 int checking=argc==2 && !strcmp(argv[1],"check");
 char *end=NULL;long duration=argc==2?strtol(argv[1],&end,10):0;
 if(!checking && (duration<1||duration>86400||!end||*end))return 2;
 int lock=open(D "/viewer.lock",O_CREAT|O_WRONLY|O_NOFOLLOW,0600);
 if(lock<0 || flock(lock,LOCK_EX|LOCK_NB))return 12;
 if(checking)return 0;
 /* zlib compress2 ABI: uLong/uLongf are unsigned long on this ARM32 build.
  * Compression runs only in this process, never in the AVA callback. */
 void *z=dlopen("libz.so.1",RTLD_NOW|RTLD_LOCAL);
 int (*compress_frame)(unsigned char*,unsigned long*,const unsigned char*,unsigned long,int)=
  z?(int (*)(unsigned char*,unsigned long*,const unsigned char*,unsigned long,int))dlsym(z,"compress2"):NULL;
 if(!compress_frame)return 7;
 struct timespec stamp;if(clock_gettime(CLOCK_MONOTONIC,&stamp))return 3;
 printf("ZCLOCK %lu %lu\n",(unsigned long)stamp.tv_sec,(unsigned long)stamp.tv_nsec);fflush(stdout);
 unsigned start=now(), renewed=0,last=0,last_frame=start;int result=0;
 static unsigned char data[307400],compressed[311000];
 ino_t previous_inode=0;
 while(now()-start<(unsigned)duration){
  unsigned t=now();if(t!=renewed){if(renew(t)){result=4;break;}renewed=t;}
  int fd=open(D "/latest.pgm",O_RDONLY|O_NOFOLLOW);
  if(fd>=0){
   struct stat st;
   if(fstat(fd,&st) || st.st_ino==previous_inode){close(fd);goto delay;}
   previous_inode=st.st_ino;
   size_t n=0;while(n<sizeof data-1){ssize_t k=read(fd,data+n,sizeof data-1-n);if(k<0&&errno==EINTR)continue;if(k<=0)break;n+=(size_t)k;}close(fd);data[n]=0;
   unsigned seq=0,sec=0,ns=0;
   if(n>307200 && n<sizeof data && sscanf((char*)data,"P5\n# %u %u %u",&seq,&sec,&ns)==3 && seq!=last && sec<=t && t-sec<=3){
    unsigned long size=sizeof compressed;
    if(compress_frame(compressed,&size,data,(unsigned long)n,1)!=0){result=8;break;}
    char header[40];int hn=snprintf(header,sizeof header,"ZFRAME %lu\n",size);
    if(write_all(STDOUT_FILENO,header,(size_t)hn)||write_all(STDOUT_FILENO,compressed,(size_t)size)){result=5;break;}last=seq;last_frame=t;
   }
  }
  delay:;
  if(t-last_frame>10){result=6;break;}
  struct timespec pause={0,10000000};nanosleep(&pause,NULL);
 }
 unlink(D "/lease");return result;
}
