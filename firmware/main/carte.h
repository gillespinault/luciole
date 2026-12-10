/*
 * Luciole² — les cartes : ce que le firmware sait du matériel qui le porte.
 *
 * Deux cartes, le M5NanoC6 et la carte Luciole v0, sur la même puce
 * (ESP32-C6) : la page d'installation ne peut pas les distinguer, et un
 * binaire du NanoC6 posé sur une carte v0 pousserait GPIO19 contre la sortie
 * du chargeur. Il n'y a donc qu'un binaire, qui reconnaît sa carte au
 * démarrage, avant de piloter la moindre broche (carte_detect). Le M5AtomS3
 * Lite (ESP32-S3), jamais validé sur matériel, n'est plus pris en charge
 * depuis 8.2.1.
 *
 * Le reste du firmware ne connaît que la description ci-dessous, et, pour la
 * carte v0, les quelques fonctions qui touchent à son alimentation. Leur
 * corps est dans carte.c ; la simulation (firmware/simulation) en donne un
 * autre, sans matériel.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "carte_v0.h"

typedef enum { L2_CARTE_NANOC6, L2_CARTE_V0 } l2_carte_id_t;

/* Brochage d'une carte. -1 = absent. */
typedef struct {
    l2_carte_id_t id;
    const char *name;
    int   rgb_data_gpio;    /* LED RGB intégrée (NanoC6) */
    int   rgb_power_gpio;   /* alimentation de cette LED */
    int   button_gpio;      /* bouton utilisateur, actif bas */
    bool  button_pullup;    /* rappel interne ; la carte v0 a le sien */
    int   blue_led_gpio;    /* LED bleue : bat avec le cœur */
    int   strip_gpio;       /* donnée du ruban (Grove), ou de la rangée de LED de la carte v0 */
    int   fixed_leds;       /* 0 : le nombre de LED est une configuration ; sinon rangée soudée */
    float led_ma;           /* une couleur à fond, pour estimer le courant ; 0 : réglage « led_ma » */
    float led_idle_ma;      /* une LED éteinte */
} l2_carte_t;

/* Reconnaît la carte. À appeler une fois, avant toute sortie. */
const l2_carte_t *carte_detect(void);
/* Ce que la reconnaissance a vu, en clair (console « carte »). */
const char *carte_evidence(void);

/* ---- Carte v0 seulement ---- */
/* État sûr : convertisseur arrêté, charge lente permise, port Grove au repos. Prépare les mesures. */
void carte_v0_start(void);
/* Batterie, USB, chargeur, annonce de la source. */
void carte_v0_measure(v0_measure_t *m);
/* Rail des LED. La donnée des LED doit être à 0 avant de l'allumer : aucune trame avant. */
void carte_v0_rail(bool on);
/* Garde de la charge : arrête le chargeur (CHG_INH à 0) ou le relâche. */
void carte_v0_charge_stop(bool stop);
/* Batterie basse : rail et radio coupés, sommeil profond jusqu'au retour de
 * l'USB. Ne revient que si l'USB est revenu entre-temps. */
void carte_v0_sleep_until_usb(void);
