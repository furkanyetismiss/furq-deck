# Furq! deck

Eski veya yedek Android telefonunu Windows bilgisayarın için **Obsidian OLED + Nebula** tasarımlı, kablosuz bir Stream Deck kontrol paneline dönüştürür.

---

## İndir (Hazır Kurulum)

| Platform | Dosya | İndirme Bağlantısı |
| :--- | :--- | :--- |
| **Windows 10 / 11 (PC)** | `Furq Deck.exe` | [**Windows EXE İndir**](https://github.com/furkanyetismiss/furq-deck/raw/main/release/Furq%20Deck.exe) |
| **Android 7+ (Telefon)** | `Furq-Deck.apk` | [**Android APK İndir**](https://github.com/furkanyetismiss/furq-deck/raw/main/release/Furq-Deck.apk) |

> **Not:** Windows imzasız EXE için SmartScreen uyarısı gösterebilir: **"Ek bilgi" → "Yine de çalıştır"** seçeneğiyle açabilirsiniz. Kurulum detayları için [release/KURULUM.txt](release/KURULUM.txt) dosyasına göz atabilirsiniz.

---

## Özellikler

- **Obsidian OLED & Nebula Tasarımı:** Donanım Stream Deck hissi veren saf siyah OLED tuşlar, 151 gömülü Nebula ikonu, sistem/uygulama tuşları için otomatik renk kodlu Nebula çerçeveleri, Koyu (OLED) ve Açık (Gümüş kasa) mod desteği.
- **Tamamen PC'den Yönetim:** Sistem tepsisinde çalışan masaüstü düzenleyici (`Furq Deck.exe`) üzerinden sayfa ekleme/sıralama, sürükle-bırak tuş düzenleme, arama + kategorili Nebula ikon seçici ve anlık telefona senkronizasyon.
- **Zengin Tuş Türleri:** Uygulama & Steam/Epic/Xbox oyun başlatıcıları, klavye kısayolları, çok adımlı makrolar, medya kontrolleri (SMTC kaynak seçimi dahil), ses/mikrofon/DDC parlaklık kaydırıcıları, canlı CPU/GPU/RAM/saat tuşları, klasörler, pencere değiştirici ve basılı tutmalı güç tuşları.
- **Ek Araçlar:** Uygulama bazlı ses mikseri, çıkış/giriş cihazı seçimi, canlı mikrofon seviye ölçer, tam ekran touchpad + klavye, boşta `DSEG7` dijital saat ekranı ve öndeki uygulamaya göre otomatik sayfa geçişi.
- **Kolay Eşleştirme:** UDP `8766` ile aynı Wi-Fi ağındaki PC'yi otomatik keşif ve 6 haneli eşleştirme kodu (yalnızca tanımlı tuşlar tetiklenebilir, admin paneli sadece `127.0.0.1` yerel erişime açıktır).

---

## Hızlı Kurulum

1. **PC:** [**Furq Deck.exe**](https://github.com/furkanyetismiss/furq-deck/raw/main/release/Furq%20Deck.exe) dosyasını çalıştırın. Güvenlik duvarı iznini onaylayın (yalnızca yerel ağ için TCP `8765` + UDP `8766`). Pencerede görünen **6 haneli kodu** not edin.
2. **Telefon:** [**Furq-Deck.apk**](https://github.com/furkanyetismiss/furq-deck/raw/main/release/Furq-Deck.apk) dosyasını kurun, ilk açılışta yerel ağ / yakındaki cihazlar iznini verin. Listeden PC'nizi seçip 6 haneli kodu girin.
3. **Ayarlara dönmek için:** Telefon ekranının sol üstündeki **`F!`** logosuna uzun basın.

---

## Geliştirme

### Sunucu (Python 3.12 + FastAPI)
```bash
cd server
python -m venv .venv
.venv\Scripts\python.exe -m pytest -q tests
.venv\Scripts\python.exe run.py
```

### Masaüstü EXE (PyInstaller)
```bash
cd server
.venv\Scripts\pyinstaller.exe --noconfirm "Furq Deck.spec"
```

### Android Kabuk (Flutter)
```bash
cd phone
flutter analyze
flutter test
flutter build apk --release --target-platform android-arm64
```
