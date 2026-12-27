# Try it yourself

*[← The whole band](spectrum.md) · Part 6 of 6*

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

## 7. Find your own Bluetooth device

Click "Bluetooth" at the top of the dashboard. Take your watch, your earbuds or another device with Bluetooth, and hold it right next to the board. Earbuds usually advertise when you open their case.

**Look at:** "Signal of the Bluetooth devices". One line should rise to the top. Click it: its row in the table is now marked. Does it say its name? Does it say who made it?

If nothing rises, the device may already be connected to your phone. Many then stop advertising. Turn Bluetooth off on the phone and try again.

## 8. Walk away

Choose the line of your device, set the range to 5 minutes, and carry the device through your home. Then put your body between it and the board.

**Look at:** how much the signal jumps, even when you stand still. That is why nobody can read the exact distance from it.

## 9. Wait for a new address

Find a device with "Private, changes" that is near you, such as your phone. Leave the dashboard open for half an hour, with the range set to 15 minutes.

**Look at:** its line. When the address changes, the line ends and another one begins at the same height. For WiScope, and for everyone else who listens, this is a new device.

## 10. Share the radio

Stay on Bluetooth for a minute and note "Advertisements per second". Then tick "Also listen to Wi-Fi", wait a minute and compare.

**Look at:** the number should be about half. [Why?](bluetooth.md#one-radio-for-two-jobs)

## 11. Heat a cup of water

This one and the next two need the [nRF24L01+ module](spectrum.md#connecting-the-module). Tick "Measure the whole band" and put the board about a meter away from your microwave oven. Heat a cup of water for 30 seconds.

**Look at:** the lower part of "How busy the whole band is". Does something wide appear, and does it end with the oven? Which networks lie on it?

## 12. Find your own network in the band

Start a large download on a device that uses 2.4 GHz and is one or two meters away from the board.

**Look at:** the line below the box of your network. Then hold the board right next to the device. [Why does it become so wide?](spectrum.md#how-to-read-the-numbers)

## 13. Find a better channel

Let it measure for 15 minutes in the place where you use Wi-Fi, with the range set to 15 minutes.

**Look at:** which of channels 1, 6 and 11 has the lowest average line and the fewest boxes. Neither is enough alone: the module does not notice weak networks, and the boxes do not say how much a network sends.

## 14. Check your own network

Click your network on the map and read "Security check". Is WPS on? Look for it in the settings of your router and turn it off.

**Look at:** the check a few seconds later. It should change by itself, and "What happened" should say that WPS was switched off. [What do the settings mean?](handshake.md#what-else-to-check-in-your-router)

## 15. Switch a network on and off

Choose "All channels, one after another", because a hotspot picks its own channel, and wait a minute. Then turn on the hotspot of your phone, set to 2.4 GHz, and turn it off again after a minute.

**Look at:** "What happened". The hotspot should appear, and later be no longer heard. Keep the phone near the board, because networks below -80 dBm are left out. That takes almost a minute, because a short silence proves nothing. Then stay on the channel of your network and turn off Wi-Fi on another device. Does it say goodbye?

## 16. See Wi-Fi as a radio signal

Click "SDR" at the top. Start a large download on a device that uses 2.4 GHz, a meter or two away from the board. This one needs no extra module.

**Look at:** how wide the block is. About 20 or 40 MHz? Is there a narrow gap in its middle? Wi-Fi leaves the center of its signal empty. Then pause the download and look for short marks at 2402, 2426 and 2480 MHz: there Bluetooth LE devices announce themselves. [How to read this screen.](spectrum.md#the-esp32-as-a-receiver)

## Look inside with Wireshark

Press "Open in Wireshark" on the dashboard. It shows every frame from that moment on, live. While a saved capture plays, the button opens that file instead.

To have Wireshark from the first frame, and to save everything too, start the dashboard like this:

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

### Bluetooth in Wireshark

A `.pcap` file can hold only one kind of data, so Bluetooth gets a file and a window of its own. The button on the dashboard opens the window for what you listen to, and it opens two if you listen to both. Without the dashboard:

```
python tools/wiscope.py --listen ble --wireshark -o captures/lab.pcap
```

This saves to `captures/lab-ble.pcap`. With `--listen both` you get both files.

| Filter | Shows |
|--------|-------|
| `btcommon.eir_ad.entry.device_name` | Advertisements with a name |
| `btcommon.eir_ad.entry.company_id == 0x004c` | Those with the company number of Apple |
| `btcommon.eir_ad.entry.uuid_16 == 0x180d` | Devices that measure the heart rate |
| `bthci_evt.bd_addr == d1:a0:b0:c0:d0:01` | Everything from one device |
| `bthci_evt.rssi > -60` | Strong ones only |

Click an advertisement and open "Bluetooth HCI Event", then "Advertising Data". There you find the parts with their length and type, as in [the drawing](bluetooth.md#what-an-advertisement-says).

You will not find the channel. The Bluetooth library does not tell WiScope on which of the three it heard an advertisement.

> Only do this with networks and devices that are yours, or with permission.
