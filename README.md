# Diyanet Awqat Salah — Home Assistant entegrasyonu

Diyanet İşleri Başkanlığı'nın resmi [Awqat Salah REST API](https://awqatsalah.diyanet.gov.tr)'sinden
namaz vakitlerini alır; vakit girdiğinde Home Assistant bildirimleri gönderir ve otomasyonlar için
takvim ile olay (event) sağlar.

## Gereksinim

Diyanet'ten alınmış bir Awqat Salah API hesabı (e-posta + şifre). Başvuru formu
<https://awqatsalah.diyanet.gov.tr> adresindedir.

## Kurulum

1. `custom_components/diyanet_awqat_salah` klasörünü Home Assistant `config/custom_components/`
   altına kopyalayın (veya bu depoyu HACS'e "Custom repository" olarak ekleyin) ve yeniden başlatın.
2. **Ayarlar → Cihazlar ve Servisler → Entegrasyon ekle → Diyanet Awqat Salah**.
3. E-posta/şifre ile giriş yapın, ardından ülke → il → ilçe seçin.
4. Entegrasyonun **Yapılandır** düğmesinden bildirim ayarlarını yapın:
   - Bildirim servisleri (ör. `notify.mobile_app_telefonum`, `notify.persistent_notification`)
     ve/veya `notify` varlıkları
   - Hangi vakitler için bildirim gönderileceği
   - Vakit girdiğinde bildirim
   - Vakitten X dakika önce hatırlatma (0 = kapalı)

"Test bildirimi gönder" düğmesiyle hedefleri deneyebilirsiniz.

## Sağlanan varlıklar

| Varlık | Açıklama |
| --- | --- |
| `sensor.<şehir>_fajr` … `_isha` | Bugünün 6 vakti (zaman damgası) |
| `sensor.<şehir>_next_prayer` | Sıradaki vakit (`fajr`, `sunrise`, `dhuhr`, `asr`, `maghrib`, `isha`) |
| `sensor.<şehir>_next_prayer_time` | Sıradaki vaktin saati |
| `sensor.<şehir>_hijri_date` | Hicri tarih (ek öznitelik: kıble saati, ay görseli) |
| `calendar.<şehir>_prayer_times` | Vakitler (15 dk'lık olaylar) ve dini günler (tüm gün) |
| `button.<şehir>_send_test_notification` | Test bildirimi |

## Otomasyon örnekleri

Takvim tetikleyicisi (akşam vaktinden 5 dakika önce ışıkları aç):

```yaml
triggers:
  - trigger: calendar
    entity_id: calendar.istanbul_prayer_times
    event: start
    offset: "-00:05:00"
conditions:
  - condition: template
    value_template: "{{ trigger.calendar_event.summary == 'Akşam' }}"
actions:
  - action: light.turn_on
    target:
      entity_id: light.salon
```

Olay tetikleyicisi (her vakitte `diyanet_awqat_salah_prayer_time` olayı yayınlanır):

```yaml
triggers:
  - trigger: event
    event_type: diyanet_awqat_salah_prayer_time
    event_data:
      type: time        # veya "reminder"
      prayer: maghrib
actions:
  - action: media_player.play_media
    target:
      entity_id: media_player.salon
    data:
      media_content_id: media-source://media_source/local/ezan.mp3
      media_content_type: music
```

Olay verisi: `type`, `prayer`, `prayer_name`, `time`, `city`, `city_id`, `entry_id`.

## API kotası

API her uca çok az sayıda istek izni verir. Entegrasyon bu yüzden aylık vakitleri bir kez çekip
diske kaydeder, yeniden başlatmalarda API'ye gitmez ve veriyi yalnızca bitmek üzereyken
(en fazla günde bir kez) yeniler. Giriş belirteçleri de saklanır.

## Geliştirme

```bash
uv venv .venv && uv pip install --python .venv/bin/python pytest-homeassistant-custom-component
.venv/bin/python -m pytest
```
