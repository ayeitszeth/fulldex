// The app's executable (install_mac.sh): macOS does not start this app from a script, so this starts launch.sh.
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char** argv)
{
    char self[4096], script[4200];
    uint32_t size = sizeof self;
    if (_NSGetExecutablePath(self, &size) != 0) return 1;
    snprintf(script, sizeof script, "%s/../Resources/launch.sh", dirname(self));
    char** args = calloc(argc + 2, sizeof *args);
    if (!args) return 1;
    args[0] = "sh";
    args[1] = script;
    for (int i = 1; i < argc; i++) args[i + 1] = argv[i];
    execv("/bin/sh", args);
    return 1;
}
