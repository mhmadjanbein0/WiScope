# Try it yourself

*[← The 4-way handshake](handshake.md) · Part 4 of 4*

Small experiments with your own network and your own devices. Start the dashboard and stay on your channel. You find it in the Networks table:

```
python tools/dashboard.py --channel 6
```

## 1. Watch a device join

Turn Wi-Fi off on your phone, wait five seconds and turn it on again.

**Look at:** "The 4-way handshake". Are all four messages there? Do it twice and compare the random numbers. Both must have changed.

## 2. Make the channel busy

Start a speed test or a large download on a device that uses 2.4 GHz.

**Look at:** "How busy each channel is" and "Who uses the network most". Then look at the orange line in "Frames over time": most of what the board hears is control frames, not data. [Why?](promiscuous-mode.md#measuring-data-that-cannot-be-read)

## 3. Check the counter

Your computer counts its own packets. On Windows, in PowerShell:

```powershell
Get-NetAdapterStatistics -Name "Wi-Fi" | Select-Object SentUnicastPackets, ReceivedUnicastPackets
```

Run it twice, one minute apart, and subtract. Compare with "Sent" and "Received" for your computer with the range set to 1 minute. This works only if the computer uses the channel you are watching.

## 4. Find a private address

Find your phone in the Devices table. Does it say "Private address"? Compare the address with the one in the phone's settings for this network. Many phones let you turn it off per network. Try it, reconnect, and see what "Made by" says. Turn it on again afterwards.

## 5. Distance

Stay on your channel and carry the board to another room.

**Look at:** the signal of your network, and the number of data frames per second. The signal drops a little, but data frames can disappear almost completely. Beacons and control frames survive, because they are sent slowly.

## 6. A hidden network is not hidden

Set your own network to "hidden" and restart the dashboard, because it remembers names. The network now appears as "Hidden network". Reconnect a phone to it. The phone has to ask for the network by name, and the answer contains the name, so WiScope shows it from then on if it heard that answer.

Hiding a network does not protect it. Set it back to normal.

## Look inside with Wireshark

Watch the frames live in Wireshark, next to the dashboard, and save them too:

```
python tools/dashboard.py --channel 6 --wireshark -o captures/lab.pcap
```

Wireshark needs a few seconds to open, and then it first gets everything that arrived in the meantime. When you close it, the dashboard and the file go on. You can open the saved file again later.

Type one of these into the filter bar:

| Filter | Shows |
|--------|-------|
| `wlan.fc.type_subtype == 0x08` | Beacons |
| `eapol` | Handshake messages |
| `wlan.fc.type_subtype == 0x19` | Block acks |
| `wlan.fc.type_subtype == 0x1b` | RTS, the request to send |
| `wlan.fc.type_subtype == 0x1c` | CTS, the permission |
| `wlan.fc.retry == 1` | Repeated frames |
| `wlan.addr == 24:0a:c4:70:9e:15` | Everything from or to one device |
| `radiotap.dbm_antsignal > -60` | Strong frames only |

Click a beacon and open "IEEE 802.11 Wireless Management" to find the name, the speeds and the security settings of a network.

Wireshark can also decrypt your own network if you give it the password and the capture contains the handshake. [Its wiki explains how](https://wiki.wireshark.org/HowToDecrypt802.11). Expect gaps, because the board does not hear every data frame. All fields are in the [filter reference](https://www.wireshark.org/docs/dfref/w/wlan.html).

> Only do this with networks and devices that are yours, or with permission.
