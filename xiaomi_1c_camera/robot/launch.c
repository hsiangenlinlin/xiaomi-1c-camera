/* HARDWARE TEST: launches AVA with its verified arguments and signal defaults.
 * Authorized supervisor use only. Does not itself stop existing processes.
 */
#define _POSIX_C_SOURCE 200809L
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int main(int argc,char **argv) {
    if(argc>2 || (argc==2 && strcmp(argv[1],"probe")))return 2;
    signal(SIGHUP,SIG_DFL);signal(SIGTERM,SIG_DFL);
    signal(SIGINT,SIG_IGN);signal(SIGQUIT,SIG_IGN);
    if(argc==2)setenv("LD_PRELOAD","/data/xiaomi_1c_camera/probe.so",1);
    else unsetenv("LD_PRELOAD");
    if(chdir("/"))return 3;
    char *args[]={"ava","-f","/ava/conf/p1904.conf","force",NULL};
    execv("/usr/bin/ava",args);return 4;
}
