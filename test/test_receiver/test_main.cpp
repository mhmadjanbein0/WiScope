// The path from raw samples to a picture of the band, with signals that we make ourselves.
#include <math.h>
#include <unity.h>

#include <vector>

#include "receiver.h"

using namespace receiver;

static constexpr size_t kRing = 16384;
static constexpr uint8_t kGain = 20;
static constexpr double kPi = 3.14159265358979;

void setUp() {}
void tearDown() {}

// What the radio writes when it is tuned to `centerMhz`: one pure tone, plus a constant.
static std::vector<uint32_t> tone(double mhz, double centerMhz, double size, size_t oldest = 0,
                                  uint8_t gain = kGain, double constant = 0) {
    std::vector<uint32_t> ring(kRing);
    for (size_t n = 0; n < kRing; ++n) {
        const double turn = 2 * kPi * (centerMhz - mhz) / 80 * n;  // it counts downwards
        const int i = lround(size * cos(turn) + constant), q = lround(size * sin(turn) - constant);
        ring[(oldest + n) % kRing] = (uint32_t(gain) << 20) | ((q & 1023u) << 10) | (i & 1023u);
    }
    return ring;
}

static size_t pointAt(double mhz) { return lround((mhz * 1000 - kFirstKhz) * 1000 / kStepHz); }

static size_t strongestPoint(const Picture& picture) {
    size_t best = 0;
    for (size_t p = 0; p < kPoints; ++p) {
        if (picture.strongest[p] < picture.strongest[best]) best = p;
    }
    return best;
}

static void test_the_steps_cover_the_band_without_a_gap() {
    double next = kFirstKhz / 1000.0;
    size_t points = 0;
    for (const Step& step : kPlan) {
        TEST_ASSERT_EQUAL(2412 + 5 * (step.channel - 1) + 10, step.centerMhz);
        TEST_ASSERT_TRUE(fabs(step.centerMhz + step.firstBin * 0.15625 - next) < 1e-9);
        // Nothing from outside the 40 MHz that the radio lets through.
        TEST_ASSERT_TRUE(step.firstBin >= -128 && step.firstBin + step.bins <= 128);
        next += step.bins * 0.15625;
        points += step.bins;
    }
    TEST_ASSERT_EQUAL(kPoints, points);
}

static void test_a_tone_is_found_where_it_is() {
    static Band band;
    for (double mhz : {2402.0, 2410.0, 2426.25, 2433.75, 2450.0, 2457.5, 2480.0}) {
        for (size_t step = 0; step < kSteps; ++step) {
            const double offset = mhz - kPlan[step].centerMhz;
            // A tone outside of what the radio hears does not reach the samples.
            const double size = fabs(offset) <= 20 ? 256 : 0;
            TEST_ASSERT_TRUE(band.add(step, kGain, tone(mhz, kPlan[step].centerMhz, size).data(), kRing, 0));
        }
        static Picture picture;
        band.take(picture);
        TEST_ASSERT_EQUAL(pointAt(mhz), strongestPoint(picture));
        // Half of the largest value is 6 dB below it, so 12 half decibels.
        TEST_ASSERT_UINT8_WITHIN(1, 12, picture.strongest[pointAt(mhz)]);
        TEST_ASSERT_UINT8_WITHIN(1, 12, picture.average[pointAt(mhz)]);
        TEST_ASSERT_TRUE(picture.strongest[(pointAt(mhz) + 40) % kPoints] > 100);
        TEST_ASSERT_EQUAL(kGain, picture.gain);
        TEST_ASSERT_EQUAL(kSteps, picture.looks);
        TEST_ASSERT_EQUAL(0, picture.clipped);
    }
}

static void test_the_average_and_the_strongest_differ() {
    static Band band;
    static Picture picture;
    const auto loud = tone(2440, 2442, 256), quiet = tone(2440, 2442, 0);
    band.add(1, kGain, loud.data(), kRing, 0);
    for (int i = 0; i < 9; ++i) band.add(1, kGain, quiet.data(), kRing, 0);
    band.take(picture);
    TEST_ASSERT_UINT8_WITHIN(1, 12, picture.strongest[pointAt(2440)]);
    TEST_ASSERT_UINT8_WITHIN(1, 32, picture.average[pointAt(2440)]);  // a tenth: 10 dB less
    TEST_ASSERT_EQUAL(10, picture.looks);
}

static void test_the_place_of_the_oldest_sample_does_not_matter() {
    static Band band;
    static Picture straight, turned;
    band.add(1, kGain, tone(2445, 2442, 200).data(), kRing, 0);
    band.take(straight);
    band.add(1, kGain, tone(2445, 2442, 200, 12345).data(), kRing, 12345);
    band.take(turned);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(straight.strongest, turned.strongest, kPoints);
}

static void test_the_constant_of_the_receiver_is_not_a_signal() {
    static Band band;
    static Picture picture;
    band.add(1, kGain, tone(2447, 2442, 100, 0, kGain, 40).data(), kRing, 0);
    band.take(picture);
    TEST_ASSERT_EQUAL(pointAt(2447), strongestPoint(picture));
    TEST_ASSERT_TRUE(picture.strongest[pointAt(2442)] > 100);
}

static void test_too_strong_a_signal_is_reported() {
    static Band band;
    static Picture picture;
    band.add(0, kGain, tone(2420, 2422, 511).data(), kRing, 0);
    band.add(0, kGain, tone(2420, 2422, 400).data(), kRing, 0);
    band.take(picture);
    TEST_ASSERT_EQUAL(2, picture.looks);
    TEST_ASSERT_EQUAL(1, picture.clipped);
}

static void test_another_gain_is_left_out() {
    static Band band;
    static Picture picture;
    TEST_ASSERT_FALSE(band.add(0, kGain, tone(2420, 2422, 200, 0, 45).data(), kRing, 0));
    TEST_ASSERT_FALSE(band.add(kSteps, kGain, tone(2420, 2422, 200).data(), kRing, 0));
    band.take(picture);
    TEST_ASSERT_EQUAL(0, picture.looks);
    for (Level level : picture.strongest) TEST_ASSERT_EQUAL(255, level);
}

static void test_a_new_picture_starts_empty() {
    static Band band;
    static Picture picture;
    band.add(1, kGain, tone(2440, 2442, 256).data(), kRing, 0);
    band.take(picture);
    band.take(picture);
    TEST_ASSERT_EQUAL(0, picture.looks);
    for (Level level : picture.average) TEST_ASSERT_EQUAL(255, level);
}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_the_steps_cover_the_band_without_a_gap);
    RUN_TEST(test_a_tone_is_found_where_it_is);
    RUN_TEST(test_the_average_and_the_strongest_differ);
    RUN_TEST(test_the_place_of_the_oldest_sample_does_not_matter);
    RUN_TEST(test_the_constant_of_the_receiver_is_not_a_signal);
    RUN_TEST(test_too_strong_a_signal_is_reported);
    RUN_TEST(test_another_gain_is_left_out);
    RUN_TEST(test_a_new_picture_starts_empty);
    return UNITY_END();
}
