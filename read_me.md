# FaileD – a program működése

Utoljára frissítve: 2026-11-29

## Áttekintés

A FaileD egy ventilátor rezgését méri, és élőben mutatja egy webes dashboardon. A cél a meghibásodás korai észrevétele; automatikus hibafelismerés még nincs benne.

```
BMI160 szenzor          3 tengelyű gyorsulás, ±2 g
      |  I2C
ESP32 firmware          25 mintát gyűjt egy csomagba
      |  WiFi, UDP 5005
udpLogger.py            rezgést számol, hibát jelez, ment
      |  írás
readings.db (SQLite)    másodperces értékek és nyers minták
      |  olvasás
app.py dashboard        másodpercenként frissülő grafikonok
```

A loggernek és a dashboardnak egyszerre kell futnia. A dashboard csak azt mutatja, amit a logger elmentett.

## Fájlok és komponensek

| Fájl | Szerepe |
| --- | --- |
| `esp32BMI160wifi/wifiBMI160/wifiBMI160.ino` | ESP32 firmware: szenzorolvasás és UDP-küldés |
| `udpLogger.py` | Fogadás, számítás, mentés |
| `app.py` | Streamlit dashboard |
| `assets/` | A dashboard képei és stíluslapja |
| `readings.db` | SQLite-adatbázis, a logger hozza létre |
| `wifiReceiver.py` | Külön vevőmodul és tesztprogram; a dashboard nem használja |
| `sketch_oct18a/sketch_oct18a.ino` | I2C-címkereső segédprogram |

### Firmware

- Indításkor alaphelyzetbe állítja a szenzort (I2C-cím: `0x69`, `DFRobot_BMI160` könyvtár), majd csatlakozik a WiFihez.
- Csak a gyorsulásmérő három tengelyét küldi, a giroszkóp adatait nem.
- 25 mintát gyűjt össze, majd elküldi egy csomagban. Ha a WiFi megszakad, újracsatlakozik.
- A WiFi-adatok (`WIFI_SSID`, `WIFI_PASS`, `PC_IP`) a helyi, Gitből kizárt `secrets.h` fájlban vannak. A `PC_PORT` és `DEVICE_ID` a firmware-ben állítható.

### Logger

- Másodpercenként kiszámítja a három tengely átlagát és rezgését.
- Az utolsó 60 másodperc nyers mintáit megőrzi az élő grafikonhoz.
- Ha a szenzor nem válaszol, ezt kiírja, és a hibás mintákat kihagyja a statisztikából.

### Dashboard

| Elem | Mit mutat |
| --- | --- |
| Readings today | A mai érvényes, 1 másodperces rekordok száma |
| Alarm | Csak a dashboard kézi „Ventilátor 1-es fokozaton üzemel” kapcsolójának bekapcsolásakor vizsgálja, hogy a mai tengelyérték kívül esik-e a 2026-12-06-i referenciaátlag ±3 szórás tartományán |
| Szenzorhiba | Jelez, ha 3 mp-ig nem érkezik csomag, mindhárom tengely legalább 5 mp-ig változatlan, csomag/mintaköz marad ki, vagy bármely tengely eléri a ±1,99 g-t |
| Vibration now (RMS) | Az utolsó 10 másodperc rezgése a három tengelyre együtt, mg-ban |
| Measured sample rate | A tényleges mintavételi frekvencia |
| Live signal | Az utolsó 10 másodperc jele, gravitáció nélkül |
| Last minute | Tengelyenkénti rezgés, 1 másodperces pontokkal |
| Last hour | Tengelyenkénti rezgés, 1 perces pontokkal |
| Last day | Tengelyenkénti rezgés, 15 perces pontokkal |

A hat ventilátorkép és az állapotikonok egyelőre rögzítettek, nem a mérésektől függenek.
Az app nem érzékeli automatikusan a ventilátor állapotát; a riasztás előtt a kezelőnek kell beállítania a kapcsolót.

## Adatformátum, adatbázis és számítások

A szenzor nyers egész számokat ad; ±2 g tartományban 16384 egység (LSB) felel meg 1 g-nek.

### UDP-csomag

Egy JSON-üzenet, itt két mintára rövidítve (élesben 25 van benne):

```json
{"id":"fan01","t":388243,"fs":100,"a":[[-15476,6088,1766],[-15536,6182,1923]]}
```

| Mező | Jelentés |
| --- | --- |
| `id` | Eszközazonosító |
| `t` | Az ESP32 indítása óta eltelt idő (ms) |
| `fs` | Névleges mintavételi frekvencia (Hz) |
| `a` | Minták: nyers X, Y, Z gyorsulás |

### Adatbázis

| Tábla | Oszlopok | Tartalom |
| --- | --- | --- |
| `readings` | `timestamp`, `ax`, `ay`, `az`, `vx`, `vy`, `vz` | Másodpercenként egy sor: átlag (`a`) és rezgés (`v`), g-ben |
| `samples` | `t`, `ax`, `ay`, `az` | Nyers minták g-ben, az utolsó 60 másodperc |

A régebbi sorokban a `vx`, `vy`, `vz` üres, ezeket a grafikonok kihagyják.

### Miért nem az átlagot rajzoljuk

A rezgés a nyugalmi érték körül ing, ezért az átlagolás kioltja, és lényegében csak a gravitáció marad. A program ezért az átlagtól való eltérést (szórást) számolja tengelyenként:

    v_x = gyök( 1/N * összeg( (a_x,i - átlag(a_x))^2 ) )

- Az „élő” RMS a három tengely négyzetes összege az utolsó 10 másodpercből.
- Az 1 és 15 perces pontok az 1 másodperces értékek négyzetes közepei.
- 1 mg = 0,001 g.

### Időbélyegek

A csomag utolsó mintája az érkezés idejét kapja, a korábbiakat a logger visszaszámolja. A minták közti időt a csomagok `t` mezőiből méri (medián), nem az `fs` értékéből. A másodpercenkénti statisztikába a csomag minden mintája az érkezés másodpercében számít bele.

## Telepítés és indítás

Napi használathoz elég a két Python-programot elindítani, és áramot adni az ESP32-nek.

### Egyszeri előkészítés

1. Telepítsd a Python-csomagokat (ezen a gépen a Python 3.15-ben vannak meg):

       py -3.15 -m pip install streamlit pandas altair numpy

2. Készítsd el a helyi konfigurációt: másold az `esp32BMI160wifi/wifiBMI160/secrets.example.h` fájlt `secrets.h` néven ugyanabba a mappába. Töltsd ki a WiFi nevét, jelszavát és a logger gépének helyi IP-címét. A `secrets.h` fájlt a Git figyelmen kívül hagyja; a firmware a fordításkor beolvassa.
3. Töltsd fel a firmware-t Arduino IDE-vel vagy a `bin\arduino-cli.exe` programmal (ESP32 Dev Module, `esp32:esp32:esp32`).

### Indítás

Két külön terminálban, a projekt mappájában:

```
py -3.15 udpLogger.py
```

```
py -3.15 -m streamlit run app.py
```

A dashboard címe: `http://localhost:8501`. Leállítás: `Ctrl+C` mindkét terminálban.

### A logger kapcsolói

| Kapcsoló | Alapérték | Jelentés |
| --- | --- | --- |
| `--host` | `0.0.0.0` | Figyelt hálózati cím |
| `--port` | `5005` | UDP-port |
| `--device` | nincs | Csak az adott eszköz adatait fogadja, pl. `fan01` |
| `--divisor` | `16384` | Nyers érték osztója (±4 g esetén `8192`) |
| `--csv` | nincs | Minden érvényes mintát CSV-fájlba is ír |

A dashboard a hibafelismerésnél 16384-es osztót feltételez. Más `--divisor` esetén az `app.py`-t is módosítani kell.

## Hibaelhárítás

Először azt ellenőrizd, fut-e a logger, és mit ír ki.

| Jelenség | Valószínű ok | Teendő |
| --- | --- | --- |
| „no signal” a dashboardon | Nem fut a logger, vagy nem érkezik adat | Indítsd el az `udpLogger.py`-t; ellenőrizd az ESP32 áramellátását és a WiFit |
| Fut a logger, de nincs adat | Megváltozott a gép IP-címe, más hálózaton van, vagy a tűzfal blokkol | Nézd meg `ipconfig` paranccsal, egyezik-e a `PC_IP`; engedélyezd az 5005-ös UDP-portot |
| A logger induláskor porthibával leáll | Másik program használja az 5005-ös portot | Állítsd le a másik loggert vagy a `wifiReceiver.py`-t |
| „Sensor not responding” | A BMI160 nem válaszol az I2C-n | Ellenőrizd a vezetékeket és a tápot, majd húzd ki és dugd vissza az ESP32-t |
| A hiba a ventilátor bekapcsolásakor jön | Laza vezeték, tápfeszültség-esés vagy motorzaj | Rögzítsd vagy forraszd a vezetékeket; próbáld a szenzort a ventilátorról levéve; külön táp, kondenzátor |

A ventilátoros hibát 2026. november 28-án figyeltük meg: bekapcsolás után a szenzor minden tengelyen -1-et adott. A pontos ok még nincs igazolva.

## Ismert korlátok és teendők

A legfontosabb korlát a mintavétel: a beállított 100 Hz helyett kb. 43 Hz.

- [ ] **Mintavétel:** 43 Hz mellett csak kb. 21 Hz alatti rezgés mérhető helyesen. A valószínű ok, hogy a szenzorkönyvtár minden olvasásnál várakozik; közvetlen regiszterolvasás kellene.
- [ ] **Szenzorhiba:** a firmware nem veszi észre, és nem indítja újra a szenzort.
- [x] **WiFi-adatok:** a WiFi-jelszó és az IP-cím helyi `secrets.h` fájlba került, amelyet a Git figyelmen kívül hagy.
- [ ] **Ventilátorállapot:** a hat ikon nem a méréseket mutatja, és a dashboard nem választja szét az eszközöket. Több szenzornál az adataik összekeverednének.
- [ ] **Napi grafikon:** csak az éjfél óta mért adatokat mutatja, az utolsó óra grafikonja is.
- [ ] **Hibafelismerés:** nincs riasztási küszöb és frekvenciaelemzés (FFT).
- [ ] **Adatvesztés:** az UDP nem küldi újra az elveszett csomagokat.

A tervben szerepel még: beüzemelés és karbantartás óta eltelt idő, észlelt anomáliák, Excel-export.
