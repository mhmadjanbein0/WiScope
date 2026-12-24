# The 4-way handshake

*[← Promiscuous mode](promiscuous-mode.md) · Part 3 of 4 · [Try it yourself →](experiments.md)*

You type the Wi-Fi password into your phone. How does the router find out that it is correct, if everyone nearby is listening? The phone must never send it. Instead, both sides prove that they know it. On WPA2 this takes four messages.

<img src="images/handshake.svg" alt="Four messages between device and network: two random numbers, two proofs, and the group key. The password is never sent." width="880">

## Step by step

**Before it starts**, both sides turn the password and the network's name into a master key. This is slow on purpose (4,096 rounds), to slow down guessing.

1. **The network sends a random number.** It is new each time, so an old recording is useless.
2. **The device answers with its own random number and a proof.** It mixes the master key, both numbers and both addresses into a new key. With part of that key it calculates a checksum over the message, called the **MIC**. Without the password you cannot make a correct one.
3. **The network proves itself.** It makes the same key and checks the proof. Then it sends its own, so the device knows that the network is genuine. It adds the group key, encrypted, for traffic that goes to everyone.
4. **The device confirms.** Both sides start to encrypt.

With a real phone, WiScope heard all four within 46 ms, and Wireshark showed the same messages in the same order.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/dashboard-handshake-dark.png">
  <img src="images/dashboard-handshake-light.png" alt="The handshake in the dashboard: each of the four messages with its explanation and the time at which it was heard." width="880">
</picture>

*The dashboard with invented example data.*

## Why the password still matters

The password is never sent. But somebody who records messages 1 and 2 has both random numbers, both addresses and the proof. Only the password is missing. They can go home, guess one, calculate the proof and compare. Nobody notices, and nothing limits the number of tries except their computer.

- **A common or short password** is found quickly, because lists of common passwords are tried first.
- **A long, random one** is out of reach. Four or five random words, or 16 random characters, are a good choice.

There is a second weakness. Whoever has the password *and* a recorded handshake can decrypt that visit, even much later.

## What WPA3 changes

WPA3 puts another exchange (**SAE**) before the four messages. It creates a new master key for every visit, and what goes over the air is not enough to test guesses. To try a password, an attacker has to talk to the network, once per guess. A recording also stays unreadable if the password becomes known later.

The four messages still follow, so WiScope should show them on WPA3 networks too, although we have only tested WPA2. They just no longer help with guessing.

If your router offers "WPA2/WPA3", use it. Devices that know WPA3 get the better protection.

## Why a message may be missing

The dashboard may show "3 of 4 messages heard". Usual reasons:

- The radio was on another channel. Stay on the channel of your network.
- The board is far from the router or the device. It needs to hear both.
- The device joined on 5 GHz.

A message heard several times is normal. The sender repeats it when no answer comes.

---

Next: [Try it yourself →](experiments.md)
