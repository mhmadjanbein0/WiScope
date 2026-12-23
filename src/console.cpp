#include "console.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

namespace console {
namespace {

struct Input {
    Stream* port;
    char line[kMaxCommandLen + 1];
    size_t length;
    bool tooLong;
};
Input inputs[] = {{&Serial0, "", 0, false}, {&HWCDCSerial, "", 0, false}};

}  // namespace

void begin() {
    Serial0.setTxBufferSize(4096);
    Serial0.begin(kBaud);
    HWCDCSerial.setTxBufferSize(8192);
    HWCDCSerial.begin();
    // How long a write may wait for the computer. With nothing connected it gives up at once.
    HWCDCSerial.setTxTimeoutMs(20);
}

void printf(const char* format, ...) {
    char line[256];
    va_list args;
    va_start(args, format);
    vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    Serial0.print(line);
    HWCDCSerial.print(line);
}

Print* pollCommand(char (&command)[kMaxCommandLen + 1]) {
    for (Input& in : inputs) {
        while (in.port->available() > 0) {
            const char c = static_cast<char>(in.port->read());
            if (c == '\n' || c == '\r') {
                const bool complete = in.length > 0 && !in.tooLong;
                in.line[in.length] = '\0';
                in.length = 0;
                in.tooLong = false;
                if (complete) {
                    strcpy(command, in.line);
                    return in.port;
                }
            } else if (in.length < kMaxCommandLen) {
                in.line[in.length++] = c;
            } else {
                in.tooLong = true;
            }
        }
    }
    return nullptr;
}

}  // namespace console
