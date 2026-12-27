// From the raw samples of the ESP32-S3's own radio to how strong each part of the band is.
//
// The radio gives 80 million samples per second. Each is two numbers, I and Q: how strong the
// signal is and where in its wave it is. A Fourier transform over 512 of them tells how much
// there is at each of 512 frequencies. The radio hears 40 MHz at a time, so the band from
// 2402 to 2482 MHz takes three steps.
//
// The levels are relative to the largest number a sample can hold. They are not dBm.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace receiver {

constexpr uint32_t kFirstKhz = 2402000;
constexpr uint32_t kStepHz = 156250;  // 80 MHz / 512
constexpr size_t kPoints = 512;       // 2402 MHz to just below 2482 MHz

// Where to tune to, and which part of what is heard there goes into the picture. The bins count
// from the middle of what the radio hears.
struct Step {
    uint8_t channel;  // the Wi-Fi channel, with the second one above it
    uint16_t centerMhz;
    int16_t firstBin;
    uint16_t bins;
};
constexpr size_t kSteps = 3;
constexpr Step kPlan[kSteps] = {{1, 2422, -128, 192}, {5, 2442, -64, 128}, {9, 2462, -64, 192}};

// Half decibels below the largest possible value: 0 is as strong as it gets, 255 is silence.
using Level = uint8_t;

struct Picture {
    uint8_t gain;      // how much the radio amplified, in steps of about 1 dB
    uint16_t looks;    // how many snapshots are in it. 0: the radio gave none that we can use
    uint16_t clipped;  // in how many of them a signal was too strong for this gain
    Level average[kPoints];
    Level strongest[kPoints];
};

constexpr size_t kBins = 512;

// A fast Fourier transform, in place, over kBins pairs of numbers (real, imaginary).
using Transform = void (*)(float* pairs);
void plainTransform(float* pairs);

// Collects snapshots until take() makes a picture of them.
class Band {
  public:
    // The board has a faster transform than plainTransform.
    explicit Band(Transform transform = plainTransform);

    // One snapshot of kPlan[step]: a ring of `size` samples (a power of two) whose oldest one is
    // at `oldest`. Returns false, and leaves it out, if the radio did not use this gain.
    bool add(size_t step, uint8_t gain, const uint32_t* ring, size_t size, size_t oldest);

    // Points that were not measured come out as silence.
    void take(Picture& out);

  private:
    void clear();

    float window_[kBins];
    alignas(16) float pairs_[2 * kBins];
    float power_[kBins];
    float sum_[kPoints], most_[kPoints];
    Transform transform_;
    uint32_t blocks_[kSteps];
    uint16_t looks_, clipped_;
    uint8_t gain_;
};

}  // namespace receiver
