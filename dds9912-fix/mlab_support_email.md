Subject: Urukul-AD9912 (4412) cards: DDS chips do not answer any SPI while their CPLDs do - diagnosis / RMA request (quote QS1601)

Dear M-Labs support,

We are the group at Hefei National Laboratory that bought a Sinara/ARTIQ crate from
you under quote QS1601 (February 2026). Two of the four Urukul cards in that crate
(the two Urukul-AD9912 / "4412" cards) have DDS chips that do not respond to SPI at
all, while the two Urukul-AD9910 / "4410" cards from the same order work perfectly.
We would like help determining whether this is a known gateware/firmware issue or a
hardware fault, and, if the cards need repair, how to proceed with an RMA.

Purchase reference / consignee (for your records)
--------------------------------------------------
* Quote QS1601, February 2026 (a copy of the quote is attached), consignee:
  Hefei National Laboratory, No.5099 Wangjiang West Road, Shushan District,
  Hefei, Anhui 230088, P.R. China
* Items relevant here: Kasli-SoC crate (chassis + "Kasli-SoC" processor),
  2x Urukul (AD9910) [4410], 2x Urukul (AD9912) [4412],
  3x SMA-TTL (2128), 1x DAC "Zotino" (5432)
* The crate was configured with IPv4 192.168.1.76/24 (and 192.168.1.77/24)
* Card order in the crate (front to back): Kasli-SoC, Urukul 9910, Urukul 9910,
  Urukul 9912, Urukul 9912, SMA-DIO 2128 x3, Zotino 5432

Our setup
---------
* Kasli-SoC core device, ARTIQ 9.9664+071b41b, host running Windows + MSYS2 (clang64)
* Variant: "hnl29", target kasli_soc, hw_rev v1.2 (the JSON we built/flashed is
  attached). We verified that this JSON regenerates our device_db exactly
  (artiq_ddb_template -> identical channel map, 61/61 channels), so we believe the
  gateware configuration and the device_db are consistent with each other.
* All four Urukuls are declared with refclk = 125 MHz, clk_sel = 2, clk_div = 0,
  proto_rev = 9, pll_en = 1 (synchronization disabled)

Symptom
-------
On the two 4412 cards (6 channels are used in our lab configuration), no DDS chip
answers any SPI transaction, while the CPLDs on the same cards answer normally:

| Test issued from ARTIQ                                                | 4410 cards   | 4412 cards                          |
|-----------------------------------------------------------------------|--------------|-------------------------------------|
| AD9912: write SER_CONF = 0x99, read register 0x003 (2 bytes)          | 0xFFFF       | 0xFFFF / 0x0000 - no answer         |
| AD9910: write CFR1 = 0x2, write AUX_DAC(0x03) = 0x1234, read back     | 0x00001234 OK| 0xFFFFFFFF / 0x00000000             |
| CPLD sta_read()                                                       | readable, proto_rev = 9, plausible rf_sw / pll_lock / drover fields | readable, proto_rev = 9, rf_sw / pll_lock / smp_err / drover / ifc_mode = 0 |

The CPLDs on the 4412 cards are alive (SPI reachable, status register readable,
configuration-register writes take effect), but none of their DDS chips reply.
Note that even the AD9910-style register read returns garbage. Since that test
first writes CFR1 (to enable SDIO readback), a plausible explanation would be that
the DDS chips never receive an IO_UPDATE, i.e. that the SPI transfers are never
latched and CFR1/SER_CONF never take effect.

What we already tried (all without effect on the 4412 cards)
------------------------------------------------------------
1. ARTIQ drivers: cpld.init() + cpld.io_rst() + AD9912.init() -> fails with
   "Urukul AD9912 product id mismatch".
2. Raw SPI sequences replicating ad9912.write()/read() and
   ad9910.write32()/read32() byte for byte, bypassing the device classes ->
   identical results. The same sequences work on the 4410 cards, so we are
   confident the sequences themselves are correct.
3. DDS MASTER_RESET: pulsing the CPLD CFG_RST bit (proto_rev 9, bit 42) -> no
   change on the 4412 cards. The same pulse did recover one 4410 channel that was
   locked up (the behaviour of your issue #1141).
4. Clock source: clk_sel 2 -> 0 with refclk 125 MHz -> 100 MHz -> no change.
5. Driving IO_UPDATE from the CPLD's internal CFG bit (urukul.RegIOUpdate, i.e.
   "io_update_device": None) instead of the Kasli TTL: we verified in the
   experiment output that this implementation was actually in use ("IO_UPDATE
   implementation in use: RegIOUpdate") and the result was unchanged - still no
   answer from any DDS chip on the 4412 cards, while the 4410 cards kept working.
6. Front-panel LEDs on the 4412 cards are lit, i.e. the cards are powered.
7. Channel map: the device_db generated from our variant JSON and the one from our
   previous non-SoC Kasli crate have identical RTIO channel maps (61 channels).

Questions
---------
1. Is the Urukul-AD9912 (4412) variant supported by the stock ARTIQ ad9912 driver
   with proto_rev = 9 CPLD gateware? Is there a dedicated or minimum CPLD gateware
   build for the 4412 variant, and could a mismatch produce exactly this behaviour
   (CPLD answers, no DDS answers)?
2. How can we read the CPLD gateware version of a Urukul? Is it stored in the card
   EEPROM (reachable through the eeprom_urukulN device), and how do we reflash the
   card CPLD if needed?
3. What does the IFC_MODE field in the Urukul status register report? Ours reads 0
   on all 16 channels of all four cards, including the working 4410 cards - should
   it be non-zero on a 9912 card?
4. Since bypassing the Kasli IO_UPDATE TTL does not help (item 5), could the
   problem be inside the card itself (CPLD-to-DDS SPI / IO_UPDATE path, or the
   AD9912 interface mode)? What would you recommend we measure with an
   oscilloscope (e.g. SCLK/SDIO/CS/IO_UPDATE at a DDS pin on a 4412 card) so that
   the result is useful for you, and would you prefer that we send the cards in
   for inspection instead?
5. Could you confirm that the variant JSON we attach matches the configuration you
   shipped for QS1601 - in particular hw_rev (we use v1.2), clk_sel and the
   "(AD9912)" entry from the "Configuration (Kasli-SoC)" section of that quote? If
   you have the original JSON, sending it to us would be very helpful.
6. If the cards need repair or reflashing by you, what is your RMA process and
   shipping address? We can provide serial numbers, photos and further measurements.

Attachments
-----------
* QS1601_SINARA_USTC_CN.pdf - our purchase quote from you (crate configuration,
  item list and the serial numbers you shipped); commercial document
* hnl29_variant.json - the variant JSON we used to build/flash the gateware
* DDS_ID_probe_report.txt - per-channel raw readback values and CPLD status
* DDS_ID_probe.py - the ARTIQ experiment used for the table above (contains the
  exact raw SPI sequences)
* Photo of the crate front panel
* Our device_db.py entries for the four Urukuls

Thank you very much for your time. Any hint as to whether this is a card fault or
something in our configuration would be very much appreciated.

Best regards,

[your name]
[group / lab, Hefei National Laboratory]
[email / phone]
[serial numbers of the two 4412 cards]
