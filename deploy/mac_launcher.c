#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
extern int _NSGetExecutablePath(char*, uint32_t*);
int main(void) {
    char raw[PATH_MAX], path[PATH_MAX], interpreter[PATH_MAX], boot[PATH_MAX];
    uint32_t len=sizeof(raw);
    if(_NSGetExecutablePath(raw,&len) || !realpath(raw,path))return 1;
    char *base=strrchr(path,'/');
    if(!base)return 1;
    *base=0;
    if(snprintf(interpreter,sizeof interpreter,"%s/../Resources/runtime/bin/python3.12",path)>=sizeof interpreter ||
       snprintf(boot,sizeof boot,"%s/../Resources/studio/desktop.py",path)>=sizeof boot)return 1;
    execl(interpreter,interpreter,"-I","-B",boot,(char*)NULL);
    return 1;
}
