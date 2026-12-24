// The board's two USB connectors, "COM" (UART) and "USB" (native), as one console.
// Text goes to both. Commands are read from both, and answered where they came from.
#pragma once

#include <Arduino.h>

namespace console {

constexpr unsigned long kBaud = 921600;  // "COM" only; the native port ignores it
constexpr size_t kMaxCommandLen = 31;

void begin();
void printf(const char* format, ...) __attribute__((format(printf, 1, 2)));

// Returns the port a complete line arrived on, with the line in `command`, or null.
Print* pollCommand(char (&command)[kMaxCommandLen + 1]);

}  // namespace console
