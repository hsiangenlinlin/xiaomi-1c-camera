/* Read the robot's state over loopback before preparing or restoring the camera.
 * Keep the installed filename and "status" argument for existing supervisors. */
#define _POSIX_C_SOURCE 200809L
#include <arpa/inet.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
static int write_all(int fd,const char *p,size_t n){while(n){ssize_t k=send(fd,p,n,MSG_NOSIGNAL);if(k<0&&errno==EINTR)continue;if(k<=0)return -1;p+=k;n-=k;}return 0;}
int main(int argc,char **argv){
 if(argc!=2 || strcmp(argv[1],"status"))return 2;
 alarm(8);
 int fd=socket(AF_INET,SOCK_STREAM,0);if(fd<0)return 3;
 struct timeval timeout={3,0};
 if(setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof timeout) || setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof timeout))return 4;
 struct sockaddr_in addr={.sin_family=AF_INET,.sin_port=htons(80)};addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
 if(connect(fd,(struct sockaddr*)&addr,sizeof addr))return 5;
 const char *request="GET /api/v2/robot/state/attributes HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
 if(write_all(fd,request,strlen(request)))return 6;
 char response[8192];size_t n=0;
 while(n<sizeof response-1){ssize_t k=recv(fd,response+n,sizeof response-1-n,0);if(k<0&&errno==EINTR)continue;if(k<0)return 7;if(!k)break;n+=(size_t)k;}
 close(fd);response[n]=0;
 if(strncmp(response,"HTTP/1.1 200",12) && strncmp(response,"HTTP/1.0 200",12))return 8;
 char *p=strstr(response,"\"__class\":\"StatusStateAttribute\"");if(!p)return 9;
 p=strstr(p,"\"value\":\"");if(!p)return 10;p+=9;
 const char *states[]={"docked","paused","idle","cleaning","returning","error"};
 for(unsigned i=0;i<sizeof states/sizeof states[0];i++){size_t len=strlen(states[i]);if(!strncmp(p,states[i],len)&&p[len]=='\"'){puts(states[i]);return 0;}}
 return 11;
}
