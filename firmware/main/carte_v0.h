/*
 * Luciole² — carte v0 : ce que le firmware sait d'elle, et ses règles d'énergie.
 *
 * Broches et ponts de mesure : lus dans hardware/v0/circuit.py, révision 0.6
 * du 18 novembre 2026 (branche carte-v0), et déjà éprouvés par le banc
 * d'essai firmware/banc-v0 sur deux cartes. La table du banc
 * (banc-v0/main/carte_v0.h) dit de chaque broche à quoi elle est reliée ; si
 * le schéma change, les deux fichiers se relisent ensemble.
 *
 * Ce fichier ne dépend pas d'ESP-IDF : les règles se déroulent aussi sur un
 * ordinateur (firmware/simulation).
 */
#pragma once
#include <stdint.h>
#include <stdbool.h>

/* ------------------------------------------------------------------ */
/* Broches (module ESP32-C6-MINI-1)                                     */
#define V0_VBAT_SENSE_GPIO  0   /* pont 470 kΩ / 200 kΩ sur la batterie : la broche lit 0,2985 × VBAT */
#define V0_PORT_SCL_GPIO    1   /* port Grove, broche 1 */
#define V0_PORT_SDA_GPIO    2   /* port Grove, broche 2 : SDA, ou donnée d'un ruban par le tampon U10 */
#define V0_BUTTON_GPIO      3   /* bouton SW3, rappel de 100 kΩ sur la carte ; 0 = appuyé */
#define V0_CC_SENSE_GPIO    4   /* moyenne des deux lignes CC de l'USB-C : le courant que la source annonce */
#define V0_BOOST_EN_GPIO    5   /* convertisseur des LED (TPS61023) ; 1 = rail en marche */
#define V0_ACC_INT_GPIO     6   /* interruption de l'accéléromètre */
#define V0_VBUS_DET_GPIO    7   /* 1 = USB présent */
#define V0_ISET_GPIO        14  /* 1 = charge rapide, 0,9 A ; 0 = charge lente, 0,4 A */
#define V0_PORT_PU_GPIO     15  /* 1 = rappels du port (I2C) ; 0 = tampon du ruban ; jamais en l'air, rail présent */
#define V0_LED_DATA_GPIO    18  /* donnée de la rangée de LED, par le tampon U9 */
#define V0_CHRG_GPIO        19  /* sortie /CHRG du chargeur TP4056, à drain ouvert ; 0 = en charge.
                                   Sur un NanoC6, cette broche alimente la LED : un firmware qui la
                                   pousserait à 1 sur une carte v0 forcerait la sortie du chargeur.
                                   D'où la reconnaissance de la carte avant toute sortie (carte.c). */
#define V0_VSEL_GPIO        20  /* 1 = rail à 5,04 V ; 0 = rail à 4,45 V */
#define V0_CHG_INH_GPIO     21  /* tirée à 0 = charge arrêtée ; relâchée = charge permise. Jamais poussée à 1 */
#define V0_ACC_SDA_GPIO     22  /* accéléromètre LIS2DH12, rappels de 10 kΩ sur la carte */
#define V0_ACC_SCL_GPIO     23

/* Batterie : VBAT, 470 kΩ, broche, 200 kΩ, masse. */
#define V0_VBAT_R_TOP_K     470
#define V0_VBAT_R_BOTTOM_K  200
static inline int v0_vbat_mv(int pin_mv) { return pin_mv * (V0_VBAT_R_TOP_K + V0_VBAT_R_BOTTOM_K) / V0_VBAT_R_BOTTOM_K; }

/* Ligne CC : la broche lit la moitié de la tension que la source pose. Seuils
 * de la norme USB Type-C divisés par deux. Un câble USB-A vers USB-C annonce
 * toujours « USB par défaut », même sur un chargeur de 2 A. */
typedef enum { V0_CC_NONE, V0_CC_500, V0_CC_1500, V0_CC_3000, V0_CC_INVALID } v0_cc_t;
static inline v0_cc_t v0_cc_class(int cc_sense_mv)
{
    if (cc_sense_mv < 100) return V0_CC_NONE;
    if (cc_sense_mv < 330) return V0_CC_500;
    if (cc_sense_mv < 615) return V0_CC_1500;
    if (cc_sense_mv < 1100) return V0_CC_3000;
    return V0_CC_INVALID;
}
static inline int v0_cc_ma(v0_cc_t c) { return c == V0_CC_500 ? 500 : c == V0_CC_1500 ? 1500 : c == V0_CC_3000 ? 3000 : 0; }

/* Accéléromètre LIS2DH12 : adresse 0x19, identifiant 0x33 (fiche ST). */
#define V0_ACC_ADDR         0x19
#define LIS2DH12_WHO_AM_I   0x0F
#define LIS2DH12_ID         0x33
#define LIS2DH12_CTRL_REG1  0x20
#define LIS2DH12_POWER_DOWN 0x07    /* valeur de mise sous tension : aucune mesure, quelques µA */

/* Rangée de LED SK6812MINI-B-012, D1 (côté module) à D15 (côté USB). Temps
 * de la fiche OPSCO, mesurés bons sur la puce le 20 novembre 2026. */
#define V0_LED_COUNT        15
#define V0_LED_MA           12.0f   /* une couleur à fond (fiche : 10 à 14,5 mA) */
#define V0_LED_IDLE_MA      0.6f    /* une LED éteinte */
#define V0_LED_T0H_NS       300
#define V0_LED_T0L_NS       900
#define V0_LED_T1H_NS       700
#define V0_LED_T1L_NS       600
#define V0_LED_RESET_US     280
#define V0_RAIL_START_MS    20      /* le convertisseur démarre en 0,7 ms (fiche) ; marge large */

/* ------------------------------------------------------------------ */
/* Règles d'énergie. Elles viennent de « Règles pour le firmware final »
 * (firmware/banc-v0/README.md). Les seuils sont prudents et provisoires :
 * aucun n'a encore été mesuré sur une carte, sauf mention.
 *
 * 1. Blanc : la fiche de la LED demande 70 % au plus quand ses trois
 *    couleurs sont allumées. Appliqué LED par LED (v0_white_cap).
 * 2. Budget du rail des LED, en mA (v0_budget_ma). Le limiteur de courant du
 *    firmware réduit toute image qui le dépasse.
 *     - Sur batterie : plein budget au-dessus de 3,7 V, puis il descend avec
 *       la tension, parce qu'un appel de courant sur une cellule basse fait
 *       passer le 3,3 V sous le seuil du superviseur (3,08 V) et redémarre
 *       la puce. La tension est lue en charge, LED allumées : si elle
 *       s'effondre, le budget suit.
 *     - Sous USB : la prise alimente la carte et le chargeur prend déjà
 *       0,4 A. Source qui annonce 1,5 A ou plus : plein budget. Sinon
 *       (USB par défaut, 0,5 A) : budget réduit. La luciole éclaire toujours
 *       pendant la charge ; avec la charge, la radio et ce budget, la carte
 *       demande alors environ 0,65 A à une prise qui en annonce 0,5 : c'est
 *       un choix, toléré par les prises essayées, à revoir si une source
 *       décroche.
 * 3. Batterie basse : sur cellule seule, sous 3,5 V une minute de suite, la
 *    luciole éteint tout et dort jusqu'au retour de l'USB. Au démarrage, sous
 *    ce seuil et sans USB, elle n'allume pas la radio et dort aussitôt.
 * 4. Garde de la charge : le chargeur n'a pas de minuterie. La charge est
 *    arrêtée si la batterie est encore sous 3,0 V après 30 minutes (cellule
 *    en défaut), ou après 10 heures de charge de suite. Elle n'est rendue
 *    qu'au retrait de l'USB : relâcher le chargeur au-dessus de 4,0 V ne le
 *    relance pas (mesuré le 8 décembre 2026), on ne joue donc pas avec.
 *    Charge lente seulement, tant que la cellule définitive n'est pas choisie.
 */
#define V0_WHITE_MAX_PCT        70
#define V0_BUDGET_MAX_MA        378     /* quinze LED en blanc à 70 % : 15 × 3 × 12 mA × 0,7 */
#define V0_BUDGET_MIN_MA        60
#define V0_BUDGET_USB_SLOW_MA   150     /* source qui annonce moins de 1,5 A */
#define V0_BUDGET_FULL_MV       3700    /* sur batterie : plein budget au-dessus */
#define V0_BUDGET_LOW_MV        3500    /* … et V0_BUDGET_LOW_MA à cette tension */
#define V0_BUDGET_LOW_MA        150
#define V0_RUN_VBAT_MIN_MV      3500    /* sur cellule seule : ni radio ni LED en dessous */
#define V0_LOW_HOLD_S           60
#define V0_CHARGE_DEAD_MV       3000
#define V0_CHARGE_DEAD_S        (30 * 60)
#define V0_CHARGE_MAX_S         (10 * 3600)
#define V0_VBAT_ALPHA           0.2f    /* lissage de la tension, une mesure par seconde */

/* Une mesure de la carte. */
typedef struct {
    int     vbat_mv;        /* batterie ; sans cellule et sous USB : la sortie du chargeur, sans signification */
    bool    usb;            /* USB présent */
    bool    charging;       /* le chargeur débite (/CHRG à 0) */
    v0_cc_t cc;             /* ce que la source annonce */
} v0_measure_t;

enum { V0_STOP_NONE, V0_STOP_DEAD_CELL, V0_STOP_TOO_LONG };

/* L'état des règles, avancé une fois par seconde. */
typedef struct {
    float vbat_f;           /* batterie lissée, mV ; 0 = pas encore de mesure */
    int   budget_ma;        /* courant admis sur le rail des LED */
    int   low_s;            /* secondes de suite sous le seuil, sur cellule seule */
    int   charge_s;         /* secondes de charge de suite */
    int   stop;             /* V0_STOP_* : charge arrêtée par la garde, jusqu'au retrait de l'USB */
    bool  sleep;            /* batterie basse : tout éteindre et dormir */
} v0_rules_t;

static inline int v0_budget_ma(int vbat_mv, bool usb, v0_cc_t cc)
{
    if (usb) return (cc == V0_CC_1500 || cc == V0_CC_3000) ? V0_BUDGET_MAX_MA : V0_BUDGET_USB_SLOW_MA;
    int b = V0_BUDGET_LOW_MA + (vbat_mv - V0_BUDGET_LOW_MV) * (V0_BUDGET_MAX_MA - V0_BUDGET_LOW_MA) / (V0_BUDGET_FULL_MV - V0_BUDGET_LOW_MV);
    return b < V0_BUDGET_MIN_MA ? V0_BUDGET_MIN_MA : b > V0_BUDGET_MAX_MA ? V0_BUDGET_MAX_MA : b;
}

/* Au démarrage : peut-on allumer la radio et les LED ? */
static inline bool v0_can_start(const v0_measure_t *m) { return m->usb || m->vbat_mv >= V0_RUN_VBAT_MIN_MV; }

/* Un pas d'une seconde. */
static inline void v0_rules_step(v0_rules_t *r, const v0_measure_t *m)
{
    r->vbat_f = r->vbat_f > 0 ? r->vbat_f + V0_VBAT_ALPHA * (m->vbat_mv - r->vbat_f) : (float)m->vbat_mv;
    r->budget_ma = v0_budget_ma((int)r->vbat_f, m->usb, m->cc);
    /* Batterie basse : la mesure brute, pas la lissée, pour qu'un seul creux remette le compte à zéro. */
    r->low_s = (!m->usb && m->vbat_mv < V0_RUN_VBAT_MIN_MV) ? r->low_s + 1 : 0;
    r->sleep = r->low_s >= V0_LOW_HOLD_S;
    if (!m->usb) { r->charge_s = 0; r->stop = V0_STOP_NONE; return; }
    if (r->stop) return;
    r->charge_s = m->charging ? r->charge_s + 1 : 0;
    if (r->charge_s >= V0_CHARGE_MAX_S) r->stop = V0_STOP_TOO_LONG;
    else if (r->charge_s >= V0_CHARGE_DEAD_S && m->vbat_mv < V0_CHARGE_DEAD_MV) r->stop = V0_STOP_DEAD_CELL;
}

/* Blanc à 70 % au plus : une LED dont les trois couleurs sont allumées est
 * réduite si leur somme dépasse 70 % de 3 × 255. La teinte ne bouge pas. */
static inline void v0_white_cap(uint8_t c[3])
{
    int sum = c[0] + c[1] + c[2], max = 3 * 255 * V0_WHITE_MAX_PCT / 100;
    if (!c[0] || !c[1] || !c[2] || sum <= max) return;
    for (int i = 0; i < 3; i++) c[i] = (uint8_t)(c[i] * max / sum);
}
