#include "receiver.h"

#include <math.h>
#include <string.h>

#include <utility>

namespace receiver {
namespace {

constexpr float kFullScale = 512;  // I and Q have 10 bits, one of them for the sign
constexpr int kLargest = 511;
constexpr float kPi = 3.14159265f;
constexpr uint32_t kGainMask = 0x7f;
constexpr size_t kLate = 32;  // the newest samples may still have been on their way

int signed10(uint32_t bits) { return static_cast<int>((bits & 1023) ^ 512) - 512; }

Level toLevel(float power) {
    if (power <= 0) return 255;
    const float level = -20 * log10f(power) + 0.5f;  // two steps per decibel
    return level <= 0 ? 0 : level >= 255 ? 255 : static_cast<Level>(level);
}

}  // namespace

Band::Band(Transform transform) : transform_(transform) {
    float sum = 0;
    for (size_t i = 0; i < kBins; ++i) sum += window_[i] = 0.5f - 0.5f * cosf(2 * kPi * i / kBins);
    for (float& w : window_) w /= sum * kFullScale;  // so that the strongest signal gives 1
    clear();
}

void Band::clear() {
    memset(sum_, 0, sizeof(sum_));
    memset(most_, 0, sizeof(most_));
    memset(blocks_, 0, sizeof(blocks_));
    looks_ = clipped_ = 0;
    gain_ = 0;
}

void plainTransform(float* pairs) {
    for (size_t i = 1, j = 0; i < kBins; ++i) {
        size_t bit = kBins >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            std::swap(pairs[2 * i], pairs[2 * j]);
            std::swap(pairs[2 * i + 1], pairs[2 * j + 1]);
        }
    }
    for (size_t half = 1; half < kBins; half *= 2) {
        for (size_t k = 0; k < half; ++k) {
            const float c = cosf(kPi * k / half), s = sinf(kPi * k / half);
            for (size_t i = k; i < kBins; i += 2 * half) {
                float* const a = pairs + 2 * i;
                float* const b = a + 2 * half;
                const float re = b[0] * c + b[1] * s, im = b[1] * c - b[0] * s;
                b[0] = a[0] - re;
                b[1] = a[1] - im;
                a[0] += re;
                a[1] += im;
            }
        }
    }
}

bool Band::add(size_t step, uint8_t gain, const uint32_t* ring, size_t size, size_t oldest) {
    if (step >= kSteps || size < kBins + kLate) return false;
    const size_t mask = size - 1, first = oldest + kLate, usable = size - kLate;
    int32_t sumI = 0, sumQ = 0;
    bool clipped = false;
    for (size_t n = 0; n < usable; ++n) {
        const uint32_t word = ring[(first + n) & mask];
        if (((word >> 20) & kGainMask) != gain) return false;
        const int i = signed10(word), q = signed10(word >> 10);
        sumI += i;
        sumQ += q;
        clipped = clipped || i >= kLargest || i <= -kLargest || q >= kLargest || q <= -kLargest;
    }
    // The receiver adds a constant of its own, which would look like a signal in the middle.
    const float meanI = static_cast<float>(sumI) / usable, meanQ = static_cast<float>(sumQ) / usable;

    size_t firstPoint = 0;
    for (size_t s = 0; s < step; ++s) firstPoint += kPlan[s].bins;
    const Step& plan = kPlan[step];
    for (size_t block = 0; block + kBins <= usable; block += kBins) {
        for (size_t n = 0; n < kBins; ++n) {
            const uint32_t word = ring[(first + block + n) & mask];
            pairs_[2 * n] = (signed10(word) - meanI) * window_[n];
            // The radio counts frequencies downwards. The minus turns that around.
            pairs_[2 * n + 1] = -(signed10(word >> 10) - meanQ) * window_[n];
        }
        transform_(pairs_);
        for (size_t n = 0; n < kBins; ++n) {
            const float re = pairs_[2 * n], im = pairs_[2 * n + 1];
            power_[n] = re * re + im * im;
        }
        // What is left of the constant.
        power_[kBins - 1] = power_[0] = power_[1] = (power_[kBins - 2] + power_[2]) / 2;
        for (size_t p = 0; p < plan.bins; ++p) {
            const float power = power_[(plan.firstBin + static_cast<int>(p)) & (kBins - 1)];
            sum_[firstPoint + p] += power;
            if (power > most_[firstPoint + p]) most_[firstPoint + p] = power;
        }
        blocks_[step]++;
    }
    gain_ = gain;
    looks_++;
    if (clipped) clipped_++;
    return true;
}

void Band::take(Picture& out) {
    out.gain = gain_;
    out.looks = looks_;
    out.clipped = clipped_;
    size_t point = 0;
    for (size_t step = 0; step < kSteps; ++step) {
        for (size_t p = 0; p < kPlan[step].bins; ++p, ++point) {
            out.average[point] = blocks_[step] ? toLevel(sum_[point] / blocks_[step]) : 255;
            out.strongest[point] = toLevel(most_[point]);
        }
    }
    clear();
}

}  // namespace receiver
