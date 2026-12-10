/*
 * Luciole² — les cartes : reconnaissance au démarrage, et alimentation de la
 * carte v0. Voir carte.h et carte_v0.h.
 */
#include <stdio.h>
#include "sdkconfig.h"
#include "luciole.h"
#include "carte.h"

#if CONFIG_IDF_TARGET_ESP32S3
/* ------------------------------------------------------------------ */
/* M5AtomS3 Lite : la puce suffit à le reconnaître.                     */
static const l2_carte_t ATOMS3 = {
    .id = L2_CARTE_ATOMS3, .name = "M5AtomS3Lite",
    .rgb_data_gpio = 35,    /* LED RGB intégrée (WS2812C) */
    .rgb_power_gpio = -1,
    .button_gpio = 41, .button_pullup = true,
    .blue_led_gpio = -1,
    .strip_gpio = 2,        /* Grove G1/G2 : à vérifier à l'ohmmètre, fil jaune = G2 supposé */
    .led_idle_ma = L2_LED_IDLE_MA,
};
const l2_carte_t *carte_detect(void) { return &ATOMS3; }
const char *carte_evidence(void) { return "ESP32-S3 : M5AtomS3 Lite"; }
void carte_v0_start(void) {}
void carte_v0_measure(v0_measure_t *m) { *m = (v0_measure_t){0}; }
void carte_v0_rail(bool on) { (void)on; }
void carte_v0_charge_stop(bool stop) { (void)stop; }
void carte_v0_sleep_until_usb(void) {}

#elif CONFIG_IDF_TARGET_ESP32C6
/* ------------------------------------------------------------------ */
/* ESP32-C6 : M5NanoC6 ou carte Luciole v0.                             */
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_rom_sys.h"
#include "esp_sleep.h"
#include "esp_wifi.h"
#include "soft_i2c.h"

static const l2_carte_t NANOC6 = {
    .id = L2_CARTE_NANOC6, .name = "M5NanoC6",
    .rgb_data_gpio = 20,    /* LED RGB intégrée (WS2812) */
    .rgb_power_gpio = 19,   /* alimentation de cette LED */
    .button_gpio = 9, .button_pullup = true,
    .blue_led_gpio = 7,
    .strip_gpio = 2,        /* Grove, fil jaune = G2 (mesuré le 12 octobre) */
    .led_idle_ma = L2_LED_IDLE_MA,
};
static const l2_carte_t V0 = {
    .id = L2_CARTE_V0, .name = "LucioleV0",
    .rgb_data_gpio = -1, .rgb_power_gpio = -1,
    .button_gpio = V0_BUTTON_GPIO, .button_pullup = false,
    .blue_led_gpio = -1,
    .strip_gpio = V0_LED_DATA_GPIO,
    .fixed_leds = V0_LED_COUNT,
    .led_ma = V0_LED_MA, .led_idle_ma = V0_LED_IDLE_MA,
};

static const soft_i2c_t BUS_ACC = { .sda = V0_ACC_SDA_GPIO, .scl = V0_ACC_SCL_GPIO };
static char s_evidence[128] = "pas encore cherche";

/* ---- mesures analogiques ---- */
static adc_oneshot_unit_handle_t s_adc;
static adc_channel_t s_ch_vbat, s_ch_cc;
static adc_cali_handle_t s_cal_vbat, s_cal_cc;

/* Les deux tensions tiennent sous 1,3 V (4,2 V de batterie donnent 1,25 V sur
 * la broche) : atténuation de 2,5 dB, la plus juste sur cette plage. */
#define V0_ADC_ATTEN ADC_ATTEN_DB_2_5

static adc_cali_handle_t cali_new(adc_channel_t ch)
{
    adc_cali_handle_t h = NULL;
    adc_cali_curve_fitting_config_t c = { .unit_id = ADC_UNIT_1, .chan = ch, .atten = V0_ADC_ATTEN, .bitwidth = ADC_BITWIDTH_DEFAULT };
    return adc_cali_create_scheme_curve_fitting(&c, &h) == ESP_OK ? h : NULL;
}

/* Prépare un canal ; le numéro vient de celui du GPIO. */
static bool adc_channel(int gpio, adc_channel_t *ch, adc_cali_handle_t *cal)
{
    adc_unit_t unit;
    if (!s_adc) {
        adc_oneshot_unit_init_cfg_t uc = { .unit_id = ADC_UNIT_1 };
        if (adc_oneshot_new_unit(&uc, &s_adc) != ESP_OK) { s_adc = NULL; return false; }
    }
    adc_oneshot_chan_cfg_t cc = { .atten = V0_ADC_ATTEN, .bitwidth = ADC_BITWIDTH_DEFAULT };
    if (adc_oneshot_io_to_channel(gpio, &unit, ch) != ESP_OK || unit != ADC_UNIT_1) return false;
    if (adc_oneshot_config_channel(s_adc, *ch, &cc) != ESP_OK) return false;
    if (!*cal) *cal = cali_new(*ch);
    return true;
}

/* Tension d'une broche en mV, moyenne de n lectures ; -1 si l'ADC ne répond pas. */
static int adc_mv(adc_channel_t ch, adc_cali_handle_t cal, int n)
{
    if (!s_adc) return -1;
    int raw, sum = 0, got = 0, mv;
    for (int i = 0; i < n + 4; i++) {
        if (adc_oneshot_read(s_adc, ch, &raw) != ESP_OK) continue;
        if (i >= 4) { sum += raw; got++; }      /* les premières lectures suivent le changement de canal */
    }
    if (!got) return -1;
    if (cal && adc_cali_raw_to_voltage(cal, sum / got, &mv) == ESP_OK) return mv;
    return (sum / got) * 1300 / 4095;           /* sans étalonnage d'usine : approché */
}

/* ---- reconnaissance ---- */
/* Au reset, toutes les broches sont des entrées : rien n'est encore poussé.
 * Deux signes de la carte v0, indépendants, cherchés sans rien pousser à 1 :
 *  1. son accéléromètre répond à son adresse et donne son identifiant, sur
 *     deux broches qui ne sont reliées à rien sur un NanoC6. Le bus est à
 *     drain ouvert : la puce ne peut que tirer une ligne à 0. Les rappels
 *     internes sont activés le temps de la question, pour qu'une ligne en
 *     l'air se lise à 1 (pas de réponse) et non au dernier niveau posé ;
 *  2. si l'accéléromètre se tait : le pont de mesure de la batterie tient sa
 *     broche au-dessus de 0 V contre le rappel interne vers la masse. Mesuré
 *     le 10 décembre 2026 : 135 mV sur une carte v0 à 4,0 V, soit 100 mV à
 *     3,0 V ; une broche en l'air (NanoC6) reste à 0 V. Ce rappel décharge
 *     le condensateur du pont (100 nF derrière 140 kΩ) : on attend qu'il
 *     soit rechargé avant de rendre la main, sinon la première lecture de la
 *     batterie serait fausse (0,99 V lus au lieu de 4,0 V, ce jour-là).
 * Un seul signe suffit : mieux vaut une carte v0 dont l'accéléromètre est
 * muet reconnue par sa batterie, qu'un GPIO19 poussé contre son chargeur. */
#define V0_DETECT_BRIDGE_MV 50

const l2_carte_t *carte_detect(void)
{
    gpio_set_level(V0_ACC_SDA_GPIO, 1);
    gpio_set_level(V0_ACC_SCL_GPIO, 1);
    gpio_config_t od = { .pin_bit_mask = 1ULL << V0_ACC_SDA_GPIO | 1ULL << V0_ACC_SCL_GPIO,
                         .mode = GPIO_MODE_INPUT_OUTPUT_OD, .pull_up_en = GPIO_PULLUP_ENABLE };
    gpio_config(&od);
    esp_rom_delay_us(500);
    uint8_t id = 0;
    int err = SOFT_I2C_NACK;
    for (int i = 0; i < 3; i++) {
        id = 0;
        err = soft_i2c_read_regs(&BUS_ACC, V0_ACC_ADDR, LIS2DH12_WHO_AM_I, &id, 1);
        if (err == SOFT_I2C_OK && id == LIS2DH12_ID) break;
        vTaskDelay(pdMS_TO_TICKS(5));
    }
    bool acc = err == SOFT_I2C_OK && id == LIS2DH12_ID;

    bool bridge = false;
    if (acc) {
        snprintf(s_evidence, sizeof(s_evidence), "accelerometre 0x%02x", id);
    } else {
        int bridge_mv = -1;
        if (adc_channel(V0_VBAT_SENSE_GPIO, &s_ch_vbat, &s_cal_vbat)) {
            gpio_pulldown_en(V0_VBAT_SENSE_GPIO);
            vTaskDelay(pdMS_TO_TICKS(30));
            bridge_mv = adc_mv(s_ch_vbat, s_cal_vbat, 16);
            gpio_pulldown_dis(V0_VBAT_SENSE_GPIO);
        }
        bridge = bridge_mv >= V0_DETECT_BRIDGE_MV;
        if (bridge) vTaskDelay(pdMS_TO_TICKS(150));     /* le pont se recharge en 14 ms : dix fois ce temps */
        if (err == SOFT_I2C_OK) snprintf(s_evidence, sizeof(s_evidence), "accelerometre : identifiant 0x%02x inattendu ; pont de batterie %d mV (seuil %d)", id, bridge_mv, V0_DETECT_BRIDGE_MV);
        else snprintf(s_evidence, sizeof(s_evidence), "accelerometre : %s ; pont de batterie %d mV (seuil %d)", soft_i2c_strerror(err), bridge_mv, V0_DETECT_BRIDGE_MV);
    }

    if (acc || bridge) {
        gpio_pullup_dis(V0_ACC_SDA_GPIO);       /* la carte a ses rappels de 10 kΩ */
        gpio_pullup_dis(V0_ACC_SCL_GPIO);
        return &V0;
    }
    /* NanoC6 : ces broches ne sont reliées à rien, on les rend. */
    gpio_reset_pin(V0_ACC_SDA_GPIO);
    gpio_reset_pin(V0_ACC_SCL_GPIO);
    if (s_adc) { adc_oneshot_del_unit(s_adc); s_adc = NULL; }
    gpio_reset_pin(V0_VBAT_SENSE_GPIO);
    return &NANOC6;
}

const char *carte_evidence(void) { return s_evidence; }

/* ---- carte v0 ---- */
/* Sortie poussée. Le niveau est écrit avant que la broche devienne une
 * sortie : elle ne passe jamais par l'autre niveau. */
static void pin_out(int gpio, int level)
{
    gpio_set_level(gpio, level);
    gpio_config_t c = { .pin_bit_mask = 1ULL << gpio, .mode = GPIO_MODE_OUTPUT };
    gpio_config(&c);
}

/* Aucun rappel interne : ceux de la carte jouent seuls. */
static void pin_in(int gpio)
{
    gpio_config_t c = { .pin_bit_mask = 1ULL << gpio, .mode = GPIO_MODE_INPUT };
    gpio_config(&c);
}

void carte_v0_start(void)
{
    pin_out(V0_BOOST_EN_GPIO, 0);               /* convertisseur arrêté, rail coupé */
    pin_out(V0_VSEL_GPIO, 0);                   /* rail à 4,45 V */
    pin_out(V0_ISET_GPIO, 0);                   /* charge lente, 0,4 A */
    gpio_set_level(V0_CHG_INH_GPIO, 1);         /* drain ouvert, relâchée : charge permise. Jamais poussée à 1 */
    gpio_config_t inh = { .pin_bit_mask = 1ULL << V0_CHG_INH_GPIO, .mode = GPIO_MODE_OUTPUT_OD };
    gpio_config(&inh);
    /* Port Grove au repos : rail coupé, PORT_PU, IO1 et IO2 à 0. Les lignes
     * d'abord, pour que le tampon s'active sur une ligne déjà posée. Cette
     * version ne se sert pas du port : il reste ainsi, rail en marche ou non
     * (tampon actif, ligne 2 à 0). */
    pin_out(V0_PORT_SDA_GPIO, 0);
    pin_out(V0_PORT_SCL_GPIO, 0);
    pin_out(V0_PORT_PU_GPIO, 0);
    pin_in(V0_BUTTON_GPIO);
    pin_in(V0_ACC_INT_GPIO);
    pin_in(V0_VBUS_DET_GPIO);
    pin_in(V0_CHRG_GPIO);
    adc_channel(V0_VBAT_SENSE_GPIO, &s_ch_vbat, &s_cal_vbat);
    adc_channel(V0_CC_SENSE_GPIO, &s_ch_cc, &s_cal_cc);
    /* L'accéléromètre ne sert pas encore : on le remet à son état de mise
     * sous tension, au cas où un autre programme l'aurait laissé en marche. */
    soft_i2c_write_reg(&BUS_ACC, V0_ACC_ADDR, LIS2DH12_CTRL_REG1, LIS2DH12_POWER_DOWN);
}

void carte_v0_measure(v0_measure_t *m)
{
    int pin = adc_mv(s_ch_vbat, s_cal_vbat, 16);
    int cc = adc_mv(s_ch_cc, s_cal_cc, 8);
    m->vbat_mv = pin < 0 ? 0 : v0_vbat_mv(pin);
    m->usb = gpio_get_level(V0_VBUS_DET_GPIO);
    m->charging = !gpio_get_level(V0_CHRG_GPIO);
    m->cc = m->usb ? v0_cc_class(cc < 0 ? 0 : cc) : V0_CC_NONE;
}

void carte_v0_rail(bool on)
{
    if (on) {
        gpio_set_level(V0_PORT_PU_GPIO, 0);     /* PORT_PU est commandée avant BOOST_EN */
        gpio_set_level(V0_BOOST_EN_GPIO, 1);
        vTaskDelay(pdMS_TO_TICKS(V0_RAIL_START_MS));
    } else {
        gpio_set_level(V0_PORT_SDA_GPIO, 0);    /* le port à 0 avant que le rail soit coupé */
        gpio_set_level(V0_PORT_SCL_GPIO, 0);
        gpio_set_level(V0_PORT_PU_GPIO, 0);
        gpio_set_level(V0_BOOST_EN_GPIO, 0);
    }
}

void carte_v0_charge_stop(bool stop)
{
    gpio_set_level(V0_CHG_INH_GPIO, stop ? 0 : 1);
}

void carte_v0_sleep_until_usb(void)
{
    if (gpio_get_level(V0_VBUS_DET_GPIO)) return;       /* l'USB vient de revenir : on reste éveillé */
    carte_v0_rail(false);
    esp_wifi_stop();                                    /* sans effet si la radio n'est pas encore allumée */
    vTaskDelay(pdMS_TO_TICKS(200));                     /* le temps que le journal parte */
    esp_sleep_enable_ext1_wakeup_io(1ULL << V0_VBUS_DET_GPIO, ESP_EXT1_WAKEUP_ANY_HIGH);
    esp_deep_sleep_start();
}

#else
#error "carte non supportée : ajouter sa description dans carte.c"
#endif
