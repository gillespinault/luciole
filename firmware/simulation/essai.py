#!/usr/bin/env python3
"""Banc d'essai du firmware sur l'ordinateur : le vrai main.c, une copie par luciole.

    python3 simulation/essai.py              tous les essais, une ligne de bilan chacun
    python3 simulation/essai.py vote ligne   quelques essais
    python3 simulation/essai.py -v vote      avec le journal des lucioles

Le banc compile sim.c (qui inclut main.c) avec un faux ESP-IDF, charge la
bibliothèque une fois par luciole, fait avancer le temps par pas de 10 ms et
porte les trames de l'une à l'autre. Radio : chaque trame est perdue avec une
probabilité donnée ; deux trames entendues dans le même pas de 10 ms par une
luciole y sont perdues toutes les deux (plus sévère que la réalité, où une
trame dure 3 à 10 ms) ; une luciole qui émet n'entend rien pendant ce pas.
« voisinage » dit qui entend qui : toute la pièce, ou une ligne où chacune
n'entend que ses voisines.

Ce que le banc ne dit pas : la vraie radio (portée, brouillage du Wi-Fi), les
pilotes d'ESP-IDF, l'USB, le courant du ruban.
"""
import ctypes
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

ICI = os.path.dirname(os.path.abspath(__file__))
ENTETES = """freertos/FreeRTOS.h freertos/task.h freertos/queue.h esp_log.h esp_timer.h esp_random.h esp_wifi.h
esp_now.h esp_event.h esp_netif.h esp_mac.h nvs_flash.h nvs.h esp_system.h esp_task_wdt.h driver/gpio.h driver/usb_serial_jtag.h
driver/usb_serial_jtag_vfs.h hal/usb_serial_jtag_ll.h led_strip.h""".split()
LEDS_MAX, CASES = 144, 22
CC_NONE, CC_500, CC_1500, CC_3000 = 0, 1, 2, 3     # ce que la source USB annonce (v0_cc_t)
V0_LEDS, V0_LED_MA, V0_IDLE_MA = 15, 12.0, 0.6      # rangée de la carte v0 (carte_v0.h)
PAS = 10_000                                # µs
TYPES = {0: "balises", 2: "ondes", 4: "votes"}


class Etat(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in
                "together near playing leds scene scene_set arg epoch seed known master expired age_s mine n".split()] + \
               [("counts", ctypes.c_int * CASES), ("team", ctypes.c_int), ("table", ctypes.c_int), ("crowd", ctypes.c_int)] + \
               [(n, ctypes.c_int) for n in "v0 rail asleep charge_stopped radio fault budget ma stop".split()] + \
               [("px", (ctypes.c_uint8 * 3) * LEDS_MAX)]


def compile_(tmp):
    inc = os.path.join(tmp, "inc")
    for h in ENTETES:
        os.makedirs(os.path.join(inc, os.path.dirname(h)), exist_ok=True)
        with open(os.path.join(inc, h), "w") as f:
            f.write('#include "faux_idf.h"\n')
    with open(os.path.join(inc, "sdkconfig.h"), "w") as f:
        f.write("#define CONFIG_IDF_TARGET_ESP32C6 1\n")
    so = os.path.join(tmp, "luciole.so")
    # -fsanitize : un index hors bornes, un flottant qui ne tient pas dans un entier ou un débordement
    # arrête le banc sur-le-champ, avec la ligne de main.c en cause.
    subprocess.run(["gcc", "-std=gnu17", "-O1", "-g", "-shared", "-fPIC", "-Wall", "-Wextra", "-Wshadow",
                    "-Wno-unused-parameter", "-Wno-unused-function",
                    "-fsanitize=undefined,float-cast-overflow", "-fno-sanitize-recover=all", "-I", inc, "-I", ICI,
                    os.path.join(ICI, "sim.c"), "-lm", "-o", so], check=True)
    return so


class Luciole:
    copies = 0

    def __init__(self, monde, mac, graine, alim=None):
        """alim : None pour un NanoC6 ; (batterie en mV, USB, en charge, annonce de la source) pour une carte v0."""
        self.mac = bytes(mac)
        self.nom = "%02x%02x" % (mac[4], mac[5])
        # Une copie du fichier par luciole : chargée sous un autre nom, elle a ses propres variables.
        # Le numéro ne resserre jamais : recopier sur un fichier déjà chargé corromprait la luciole qui s'en sert.
        Luciole.copies += 1
        chemin = os.path.join(monde.tmp, "l%d.so" % Luciole.copies)
        shutil.copy(monde.so, chemin)
        self.lib = ctypes.CDLL(chemin)
        self.lib.sim_step.argtypes = [ctypes.c_int64]
        self.lib.sim_boot.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_int64, ctypes.c_int]
        self.lib.sim_rx.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_int64]
        self.lib.sim_console.argtypes = [ctypes.c_char_p]
        self.tampon = ctypes.create_string_buffer(65536)
        self.lib.sim_skip.argtypes = [ctypes.c_int64]
        self.allumee = True
        self.lib.sim_board(int(alim is not None))
        if alim is not None:
            self.alim(*alim)
        self.lib.sim_boot(self.mac, graine, monde.t, int(monde.bavard))
        self.sortie()

    def alim(self, mv, usb=False, charge=False, annonce=0):
        """Carte v0 : ce qu'elle mesure à partir de maintenant."""
        self.lib.sim_power(int(mv), int(usb), int(charge), int(annonce))

    def cmd(self, ligne):
        self.lib.sim_console(ligne.encode())

    def sortie(self):
        self.lib.sim_out(self.tampon, len(self.tampon))
        return self.tampon.value.decode("utf-8", "replace")

    def recoit(self, mac, trame, t):
        """Une trame arrive par la radio, telle quelle : pour les trames qu'aucune luciole n'émettrait."""
        self.lib.sim_rx(bytes(mac), -60, bytes(trame), len(trame), t)

    def status(self, monde):
        """L'état que donne la console, lu comme le lisent les pages : None si la ligne n'est pas du JSON."""
        self.sortie()
        self.cmd("status")
        monde.pas()
        lignes = [x for x in self.sortie().splitlines() if x.startswith('{"t"')]
        try:
            return json.loads(lignes[-1]) if lignes else None
        except ValueError:
            return None

    def etat(self):
        e = Etat()
        self.lib.sim_get(ctypes.byref(e))
        return e


class Monde:
    """voisinage(i, j) -> vrai si i entend j. pertes : probabilité qu'une trame se perde."""

    def __init__(self, so, tmp, n, pertes=0.0, voisinage=None, collisions=True, graine=1, bavard=False):
        self.so, self.tmp, self.bavard = so, tmp, bavard
        self.rnd = random.Random(graine)
        self.t = 1_000_000
        self.pertes, self.voisinage, self.collisions = pertes, voisinage, collisions
        self.l = []
        self.trames = {}                    # type -> [nombre, octets]
        for _ in range(n):
            self.ajoute()

    def ajoute(self, mac=None, alim=None):
        mac = mac or bytes([0x02, 0, self.rnd.randrange(256), self.rnd.randrange(256), self.rnd.randrange(256), self.rnd.randrange(256)])
        self.l.append(Luciole(self, mac, self.rnd.randrange(1 << 30), alim))
        return self.l[-1]

    def saute(self, secondes):
        """Longue durée : chaque luciole avance seule, sans radio entre elles."""
        self.t += int(secondes * 1e6)
        for a in self.l:
            if a.allumee:
                a.lib.sim_skip(self.t)

    def pas(self):
        self.t += PAS
        emises = []
        buf = ctypes.create_string_buffer(256)
        for i, a in enumerate(self.l):
            if not a.allumee:
                continue
            a.lib.sim_step(self.t)
            while True:
                n = a.lib.sim_tx(buf)
                if not n:
                    break
                emises.append((i, buf.raw[:n]))
                c = self.trames.setdefault(buf.raw[3], [0, 0])
                c[0] += 1
                c[1] += n
            if self.bavard:
                s = a.sortie()
                if s.strip():
                    print("\n".join("  [%s %7.2f] %s" % (a.nom, self.t / 1e6, x) for x in s.splitlines() if x.strip()))
        if not emises:
            return
        parle = {i for i, _ in emises}
        for j, b in enumerate(self.l):
            if not b.allumee or j in parle:
                continue
            recues = [(i, d) for i, d in emises if (self.voisinage is None or self.voisinage(j, i))]
            if self.collisions and len(recues) > 1:
                continue
            for i, d in recues:
                if self.rnd.random() >= self.pertes:
                    b.lib.sim_rx(self.l[i].mac, -60, d, len(d), self.t + 3000)

    def tourne(self, secondes, jusqua=None, chaque=None):
        """Avance de `secondes`, ou jusqu'à ce que jusqua() soit vrai. Rend le temps écoulé, ou None si jamais vrai."""
        debut = self.t
        fin = self.t + int(secondes * 1e6)
        while self.t < fin:
            self.pas()
            if chaque:
                chaque()
            if jusqua and (self.t - debut) % 100_000 == 0 and jusqua():
                return (self.t - debut) / 1e6
        return None if jusqua else secondes

    def vivantes(self):
        return [a for a in self.l if a.allumee]

    def occupation(self, secondes):
        """Part du temps d'antenne : 250 kbit/s, 43 octets d'en-têtes et 1 ms de préambule par trame (hypothèses de l'étude)."""
        return {TYPES.get(k, str(k)): (c[0] / secondes, 100 * c[0] * (1e-3 + (c[1] / c[0] + 43) * 8 / 250e3) / secondes)
                for k, c in sorted(self.trames.items()) if c[0]}


# ---------------------------------------------------------------- essais
def en_ligne(portee):
    return lambda i, j: abs(i - j) <= portee


def decompte_vrai(m, cases):
    c = [0] * cases
    for a in m.vivantes():
        c[a.etat().mine] += 1
    return c


def tous_d_accord(m, cases, qui=None):
    vrai = decompte_vrai(m, cases)
    return all(list(a.etat().counts[:cases]) == vrai for a in (qui or m.vivantes()))


def essai_ensemble(F):
    """Deux lucioles côte à côte qui perdent des balises : ne plus retomber « seule »."""
    out = []
    for n, pertes, minutes in ((2, 0.20, 60), (2, 0.30, 60), (5, 0.20, 20)):
        m = F(n, pertes=pertes, collisions=False)
        m.tourne(20)
        avant = [a.etat().together for a in m.l]
        chutes = [0]

        def compte():
            if m.t % 100_000:
                return
            for k, a in enumerate(m.l):
                e = a.etat().together
                if avant[k] and not e:
                    chutes[0] += 1
                avant[k] = e
        m.tourne(minutes * 60, chaque=compte)
        out.append(("%d lucioles, %d %% de balises perdues, %d min : retours à « seule »" % (n, pertes * 100, minutes), chutes[0] == 0, str(chutes[0])))
    # Une voisine qui s'éteint : l'arc-en-ciel revient, après une dizaine de secondes.
    m = F(2, pertes=0.05, collisions=False)
    m.tourne(20)
    m.l[1].allumee = False
    d = m.tourne(30, jusqua=lambda: not m.l[0].etat().together)
    out.append(("la voisine s'éteint : « seule » après", d is not None and 8 <= d <= 14, "%s s" % d))
    return out


def essai_onde(F):
    m = F(5, pertes=0.10)
    m.tourne(15)
    m.l[0].cmd("clic")
    d = m.tourne(2, jusqua=lambda: all(a.etat().playing for a in m.l))
    fin = m.tourne(8, jusqua=lambda: not any(a.etat().playing for a in m.l))
    return [("onde : jouée par toutes après", d is not None and d <= 0.6, "%s s" % d),
            ("onde : finie pour toutes après (le retour de l'arc-en-ciel est vu par l'essai « arcenciel »)", fin is not None and 4.5 <= (d or 0) + fin <= 5.5, "%.1f s" % ((d or 0) + (fin or 99)))]


def essai_arcenciel(F):
    """Ensemble, l'arc-en-ciel continue et c'est le cœur qui fixe la luminosité."""
    m = F(3, pertes=0.05)
    m.tourne(15)

    def releve(secondes):
        """Par luciole : la lumière totale du ruban à chaque pas, et les couleurs dominantes vues sur le ruban."""
        lum, dom = [[] for _ in m.l], [set() for _ in m.l]
        for _ in range(int(secondes * 1e6 / PAS)):
            m.pas()
            for i, a in enumerate(m.l):
                e = a.etat()
                px = [tuple(p) for p in e.px[:e.leds]]
                lum[i].append(sum(sum(p) for p in px))
                dom[i] |= {max(range(3), key=lambda k: p[k]) for p in px if sum(p)}
        return lum, dom

    lum, dom = releve(2.5)
    out = [("par défaut : ensemble, rouge, vert et bleu sur chaque ruban", all(a.etat().together for a in m.l) and all(d == {0, 1, 2} for d in dom), "couleurs dominantes %s" % [sorted(d) for d in dom])]
    creux = [min(l) / max(l) for l in lum]
    out.append(("… et le ruban bat : creux sous le tiers du sommet", all(c < 0.34 for c in creux), "creux à %s du sommet" % ", ".join("%.2f" % c for c in creux)))
    sommets = [l.index(max(l)) * PAS / 1000 for l in lum]
    ecart = max((abs(a - b) + 416) % 833 - 416 for a in sommets for b in sommets)   # 833 ms entre deux battements
    out.append(("… au même instant sur les trois", abs(ecart) <= 40, "écart de %d ms au plus" % abs(ecart)))
    m.l[0].cmd("clic")
    m.tourne(2, jusqua=lambda: all(a.etat().playing for a in m.l))
    fin = m.tourne(8, jusqua=lambda: not any(a.etat().playing for a in m.l))
    lum, dom = releve(2.5)
    out.append(("… et l'arc-en-ciel revient après une onde", fin is not None and all(d == {0, 1, 2} for d in dom), "onde finie : %s" % (fin is not None)))
    return out


def essai_equipes(F):
    out = []
    for n, k in ((15, 3), (20, 4), (20, 5), (13, 3)):
        m = F(n, pertes=0.10)
        m.tourne(12)
        m.l[0].cmd("scene equipes %d" % k)
        d = m.tourne(10, jusqua=lambda: all(a.etat().scene == 1 and a.etat().epoch == m.l[0].etat().epoch for a in m.l))
        tailles = [0] * k
        for a in m.l:
            tailles[a.etat().team] += 1
        out.append(("%d lucioles en %d équipes : adoptée après" % (n, k), d is not None and d <= 1.5, "%s s" % d))
        out.append(("%d lucioles en %d équipes : effectifs" % (n, k), max(tailles) - min(tailles) <= (1 if n % k else 0), "/".join(map(str, tailles))))
    # Une retardataire, puis le retour à la normale.
    tard = m.ajoute()
    d = m.tourne(10, jusqua=lambda: tard.etat().scene == 1)
    out.append(("une luciole allumée après coup prend la scène après", d is not None and d <= 2, "%s s" % d))
    m.l[0].cmd("scene normale")
    d = m.tourne(10, jusqua=lambda: all(a.etat().scene == 0 for a in m.l))
    out.append(("retour à la normale après", d is not None and d <= 1.5, "%s s" % d))
    return out


def vote(F, n, scene, cases, pertes, voisinage=None, duree_clics=8, titre=""):
    m = F(n, pertes=pertes, voisinage=voisinage)
    m.tourne(12)
    m.trames.clear()
    t0 = m.t
    m.l[0].cmd("scene " + scene)
    d_scene = m.tourne(30, jusqua=lambda: all(a.etat().scene >= 2 and a.etat().epoch == m.l[0].etat().epoch for a in m.l))
    clics = sorted((m.t + m.rnd.randrange(int(duree_clics * 1e6)), i) for i in range(n) for _ in range(m.rnd.choice([0, 1, 1, 2, 3, 5] if cases > 3 else [0, 1, 1, 2, 3])))

    def clique():
        while clics and clics[0][0] <= m.t:
            m.l[clics.pop(0)[1]].cmd("clic")
    m.tourne(duree_clics + 0.05, chaque=clique)
    d_maitre = m.tourne(120, jusqua=lambda: tous_d_accord(m, cases, [m.l[0]]))
    d_tous = 0 if tous_d_accord(m, cases) else m.tourne(120, jusqua=lambda: tous_d_accord(m, cases))
    occ = m.occupation((m.t - t0) / 1e6)
    vrai = decompte_vrai(m, cases)
    detail = "décompte %s" % vrai + " | canal : " + ", ".join("%s %.0f/s %.1f %%" % (k, v[0], v[1]) for k, v in occ.items())
    return m, [("%s : scène adoptée par toutes après" % titre, d_scene is not None, "%s s" % d_scene),
               ("%s : décompte exact chez le maître, après le dernier appui" % titre, d_maitre is not None, "%s s" % d_maitre),
               ("%s : décompte exact chez toutes, ensuite" % titre, d_tous is not None, "%s s" % d_tous),
               ("%s : charge" % titre, True, detail)]


def essai_vote(F):
    m, out = vote(F, 20, "vote", 3, 0.20, titre="vote, 20 dans une pièce, 20 % de pertes")
    # Une luciole redémarre : le groupe lui rend son vote.
    k = next(i for i, a in enumerate(m.l) if i and a.etat().mine)
    avant = m.l[k].etat().mine
    mac = m.l[k].mac
    m.l[k].allumee = False
    m.tourne(1)
    m.l[k] = Luciole(m, mac, 12345)
    d = m.tourne(20, jusqua=lambda: m.l[k].etat().scene == 2 and m.l[k].etat().mine == avant and tous_d_accord(m, 3))
    out.append(("une luciole redémarre : elle retrouve son vote, décompte intact, après", d is not None and d <= 5, "%s s" % d))
    return out


def essai_jauge(F):
    return vote(F, 20, "jauge", 12, 0.20, titre="jauge, 20 dans une pièce, 20 % de pertes")[1]


def essai_ligne(F):
    """De proche en proche : 12 lucioles en ligne, chacune n'entend que deux voisines de chaque côté."""
    return vote(F, 12, "vote", 3, 0.10, voisinage=en_ligne(2), titre="vote, 12 en ligne (6 sauts), 10 % de pertes")[1]


def essai_salle(F):
    return vote(F, 60, "jauge", 12, 0.10, titre="jauge, 60 dans une pièce, 10 % de pertes")[1]


def essai_maitre(F):
    """Le maître s'éteint : la scène s'efface seule au bout de dix minutes."""
    m = F(5, pertes=0.10)
    m.tourne(12)
    m.l[0].cmd("scene vote")
    m.tourne(5)
    for a in m.l[1:3]:
        a.cmd("clic")
    m.tourne(60)
    ages = [a.etat().age_s for a in m.l[1:]]
    tient = all(a.etat().scene == 2 for a in m.l[1:]) and max(ages) <= 8
    m.l[0].allumee = False
    d = m.tourne(700, jusqua=lambda: all(a.etat().scene == 0 for a in m.l[1:]))
    return [("maître présent : la scène tient, âge entendu faible", tient, "âges %s s" % ages),
            ("maître éteint : toutes redevenues normales après", d is not None and 595 <= d <= 625, "%s s" % d)]


def courant_v0(a):
    """Courant du rail d'une carte v0 pour l'image qu'elle vient d'envoyer, en mA, et sa LED la plus blanche (somme des trois couleurs)."""
    px = [tuple(p) for p in a.etat().px[:V0_LEDS]]
    blanc = max((sum(p) for p in px if min(p) > 0), default=0)
    return V0_LEDS * V0_IDLE_MA + sum(map(sum, px)) * V0_LED_MA / 255, blanc


def essai_v0(F):
    """La carte v0 : reconnue, quinze LED, et ses règles d'énergie (carte_v0.h)."""
    out = []
    BLANC_MAX = 3 * 255 * 70 // 100

    def carte(alim, n=0):
        m = F(n, pertes=0.05)
        return m, m.ajoute(alim=alim)

    def pire(m, a, secondes):
        """Plus fort courant et LED la plus blanche sur la durée, image par image."""
        vu = [0.0, 0]

        def regarde():
            ma, blanc = courant_v0(a)
            vu[0], vu[1] = max(vu[0], ma), max(vu[1], blanc)
        m.tourne(secondes, chaque=regarde)
        return vu

    # Sous USB, source qui annonce 0,5 A, en charge.
    m, a = carte((4000, True, True, CC_500))
    e = a.etat()
    out.append(("sous USB : quinze LED, rail et radio allumés, aucune trame rail coupé", e.leds == 15 and e.rail and e.radio and not e.fault, "%d LED, défaut %d" % (e.leds, e.fault)))
    m.tourne(3)
    a.cmd("clic")
    ma, blanc = pire(m, a, 6)
    out.append(("sous USB, 0,5 A annoncé : onde comprise, le rail reste sous 150 mA", a.etat().budget == 150 and ma <= 151, "%.0f mA au plus" % ma))
    a.cmd("test white")
    ma, blanc = pire(m, a, 2)
    out.append(("sous USB, 0,5 A annoncé : tout en blanc reste sous 150 mA", 100 <= ma <= 151, "%.0f mA" % ma))
    a.alim(4000, True, True, CC_1500)
    ma, blanc = pire(m, a, 3)
    out.append(("source de 1,5 A : blanc à 70 % au plus par LED, 378 mA au plus", a.etat().budget == 378 and 300 <= ma <= 379 and 0 < blanc <= BLANC_MAX, "%.0f mA, LED la plus blanche %d sur 765" % (ma, blanc)))
    a.cmd("leds 30")
    m.tourne(0.5)
    out.append(("« leds 30 » refusé : la rangée est soudée", a.etat().leds == 15 and "soudees" in a.sortie(), "%d LED" % a.etat().leds))

    # Sur batterie : le budget suit la tension (lissée : on lui laisse 40 s).
    for mv, attendu in ((3900, 378), (3600, 264), (3500, 150), (3440, 81)):
        m, a = carte((3900, False, False, CC_NONE))
        a.cmd("test white")
        a.alim(mv)
        m.tourne(40)
        ma, blanc = pire(m, a, 3)
        b = a.etat().budget
        out.append(("sur batterie à %.2f V : budget de %d mA, tenu en blanc" % (mv / 1000, attendu), abs(b - attendu) <= 3 and ma <= b + 1, "budget %d, %.0f mA" % (b, ma)))

    # Batterie basse : une minute de suite sous 3,5 V.
    m, a = carte((3700, False, False, CC_NONE))
    m.tourne(5)
    a.alim(3450)
    m.tourne(30)
    a.alim(3600)
    m.tourne(2)
    a.alim(3450)
    m.tourne(50)
    e = a.etat()
    out.append(("batterie sous 3,5 V, 30 s puis 50 s séparées par une remontée : toujours éveillée", not e.asleep and e.rail, "endormie %d" % e.asleep))
    d = m.tourne(30, jusqua=lambda: a.etat().asleep)
    e = a.etat()
    noir = not any(sum(p) for p in e.px[:V0_LEDS])
    out.append(("… puis une minute de suite : LED noires, rail et radio coupés, sommeil", bool(e.asleep) and not e.rail and not e.radio and noir, "après %s s de plus" % d))

    # Au démarrage.
    m, a = carte((3400, False, False, CC_NONE))
    e = a.etat()
    out.append(("démarrage à 3,40 V sans USB : ni radio ni rail, sommeil aussitôt", bool(e.asleep) and not e.radio and not e.rail and not e.fault, "radio %d, rail %d" % (e.radio, e.rail)))
    m, a = carte((3400, True, True, CC_500))
    e = a.etat()
    out.append(("démarrage à 3,40 V sous USB : elle démarre", not e.asleep and e.radio and e.rail, "radio %d, rail %d" % (e.radio, e.rail)))

    # Garde de la charge.
    m, a = carte((2900, True, True, CC_500))
    m.saute(29 * 60)
    avant = a.etat().charge_stopped
    m.saute(2 * 60)
    e = a.etat()
    out.append(("batterie encore à 2,9 V après 30 min de charge : charge arrêtée", not avant and e.charge_stopped and e.stop == 1, "à 29 min %d, à 31 min %d" % (avant, e.charge_stopped)))
    a.alim(3600, False, False)
    m.tourne(2)
    out.append(("… et rendue au retrait de l'USB", not a.etat().charge_stopped and a.etat().stop == 0, "arrêt %d" % a.etat().charge_stopped))
    m, a = carte((4000, True, True, CC_500))
    m.saute(9.9 * 3600)
    avant = a.etat().charge_stopped
    m.saute(0.2 * 3600)
    e = a.etat()
    out.append(("dix heures de charge de suite : charge arrêtée", not avant and e.charge_stopped and e.stop == 2, "à 9,9 h %d, à 10,1 h %d" % (avant, e.charge_stopped)))
    m, a = carte((4000, True, True, CC_500))
    m.saute(6 * 3600)
    a.alim(4150, True, False, CC_500)
    m.saute(60)
    a.alim(4050, True, True, CC_500)
    m.saute(6 * 3600)
    out.append(("six heures, une fin de charge, puis six heures : pas d'arrêt", not a.etat().charge_stopped, "arrêt %d" % a.etat().charge_stopped))

    # Avec des NanoC6 : mêmes trames, même groupe.
    m = F(2, pertes=0.10)
    v = [m.ajoute(alim=(3900, False, False, CC_NONE)), m.ajoute(alim=(4000, True, True, CC_500))]
    d = m.tourne(20, jusqua=lambda: all(x.etat().together for x in m.l))
    out.append(("deux cartes v0 et deux NanoC6 : ensemble après", d is not None and d <= 12, "%s s" % d))
    m.tourne(3)
    v[0].cmd("clic")
    d = m.tourne(2, jusqua=lambda: all(x.etat().playing for x in m.l))
    out.append(("onde lancée par une carte v0 : jouée par toutes après", d is not None and d <= 0.6, "%s s" % d))
    e = m.l[0].etat()
    out.append(("le NanoC6 voisin : dix LED, aucune commande de carte v0", e.leds == 10 and not e.v0 and not e.fault, "%d LED, défaut %d" % (e.leds, e.fault)))
    return out


def balise(seq, nom=b"", scene=bytes(8), vote=0, version=0, phase=0):
    """Une balise du firmware 8 : 16 octets du contrat v1, le nom, la scène, le vote."""
    return b"L2" + bytes([1, 0, 0, 21, 255, 0]) + struct.pack("<II", phase, seq) + nom.ljust(8, b"\0")[:8] + scene + bytes([vote, version])


def essai_hostile(F):
    """Ce qui vient de la radio ou de la console n'est pas sûr : rien ne doit casser l'état que lisent les pages."""
    out = []
    m = F(2, pertes=0.0)
    a = m.l[0]
    m.tourne(6)
    intrus = bytes([0x02, 0, 9, 9, 9, 9])
    # Un nom fait de guillemets, de barres obliques inverses et d'octets hors ASCII, assez régulier pour entrer en table.
    for k in range(12):
        a.recoit(intrus, balise(k, nom=b'a"\\\xff\n\x01b'), m.t)
        m.tourne(0.5)
    e = a.status(m)
    noms = [n["name"] for n in e["nb"]] if e else None
    out.append(("nom de voisine hostile : la ligne d'état reste du JSON, nom nettoyé", e is not None and "ab" in noms, "noms %s" % noms))
    # Champs extrêmes : phase et numéros au maximum, scène de type inconnu, vote hors bornes.
    scene_jauge = bytes([3, 255]) + struct.pack("<HH", 7, 7) + bytes([0, 1])
    for k in range(4):
        a.recoit(intrus, balise(0xFFFFFFFF - k, scene=bytes([200, 255, 255, 255, 255, 255, 255, 1]), vote=255, version=255, phase=0xFFFFFFFF), m.t)
        a.recoit(intrus, balise(k, scene=scene_jauge, vote=255, version=200 + k), m.t)
        m.tourne(0.3)
    a.cmd("clic")
    m.tourne(1)
    e = a.status(m)
    out.append(("champs au maximum, scène inconnue, vote hors bornes : elle tourne encore", e is not None and e["scene"]["type"] == 3, "scène %s" % (e and e["scene"]["type"])))
    # Trames tirées au hasard, des trois types, de toutes longueurs, dans une scène de vote.
    rnd = random.Random(7)
    for k in range(6000):
        n = rnd.randrange(4, 251)
        trame = b"L2" + bytes([rnd.choice([1, 1, 1, 0, 2, 255]), rnd.choice([0, 2, 4, 4, 1, 9])]) + bytes(rnd.randrange(256) for _ in range(n - 4))
        a.recoit(bytes([2, 0] + [rnd.randrange(256) for _ in range(4)]), trame, m.t)
        if k % 40 == 0:
            a.cmd(rnd.choice(["clic", "scene", "status", "onde"]))
        m.pas()
    m.tourne(3)
    e = a.status(m)
    out.append(("6 000 trames au hasard : elle tourne encore, état lisible", e is not None, "voisines %s" % (e and len(e["nb"]))))
    # Console.
    m = F(1)
    a = m.l[0]
    m.tourne(1)
    a.cmd("set heart_floor nan")
    a.cmd("set rainbow_b inf")
    m.tourne(0.5)
    refus = a.sortie().count("hors limites")
    e = a.status(m)
    out.append(("« set » avec nan ou inf : refusé, l'état reste du JSON", refus == 2 and e is not None, "%d refus" % refus))
    # L'essai du ruban n'a plus qu'un mode : ce qui n'est pas « white » l'arrête.
    a.cmd("test white")
    m.tourne(0.2)
    blanc = all(tuple(p) == tuple(a.etat().px[0]) and p[0] == p[1] == p[2] > 0 for p in a.etat().px[:a.etat().leds])
    a.cmd("test chase")
    m.tourne(0.2)
    e = a.status(m)
    out.append(("essai du ruban : « white » allume tout en blanc, tout autre mot l'arrête", blanc and e is not None and e["test"] == 0, "test %s" % (e and e["test"])))
    a.cmd("x" * 64 + "leds 99")             # le tampon de la console fait 64 octets
    m.tourne(0.5)
    s = a.sortie()
    out.append(("ligne trop longue : jetée en entier, sa fin n'est pas une commande", "enregistre" not in s, "« leds 99 » %s" % ("exécuté" if "enregistre" in s else "ignoré")))
    a.cmd('name Zo"e\\')
    e = a.status(m)
    a.cmd("name -")
    e2 = a.status(m)
    out.append(("nom : guillemet et barre inverse retirés ; « name - » l'efface", e is not None and e["name"] == "Zoe" and e2 is not None and e2["name"] == "", "%r puis %r" % (e and e["name"], e2 and e2["name"])))
    # Console USB : file d'émission qui ne part plus (le firmware ne voit que cela, pas sa cause).
    a.lib.sim_usb(0)
    m.tourne(2)
    calme = a.lib.sim_usb(1)
    m.tourne(0.4)
    tot = a.lib.sim_usb(1)
    m.tourne(2.1)
    relances = a.lib.sim_usb(0) - tot
    m.tourne(2)
    apres = a.lib.sim_usb(0) - tot - relances
    out.append(("console USB bloquée : tampon relancé toutes les demi-secondes, rien quand tout part",
                calme == 0 and tot == 0 and relances == 4 and apres == 0, "%d avant, %d en 2,1 s de blocage, %d après" % (tot, relances, apres)))
    a.cmd("test white")
    m.tourne(100)
    blanc = a.etat().px[3][0] == a.etat().px[3][2] > 0
    m.tourne(25)
    e = a.status(m)
    out.append(("mode test : s'arrête seul après deux minutes", blanc and e is not None and e["test"] == 0, "test %s" % (e and e["test"])))
    return out


ESSAIS = {"hostile": essai_hostile, "v0": essai_v0, "ensemble": essai_ensemble, "onde": essai_onde, "arcenciel": essai_arcenciel, "equipes": essai_equipes, "vote": essai_vote,
          "jauge": essai_jauge, "ligne": essai_ligne, "salle": essai_salle, "maitre": essai_maitre}


def main():
    args = [a for a in sys.argv[1:] if a != "-v"]
    bavard = "-v" in sys.argv
    tmp = tempfile.mkdtemp(prefix="luciole-sim-")
    try:
        so = compile_(tmp)
        echecs = 0
        for nom in (args or ESSAIS):
            def F(n, **kw):
                return Monde(so, tmp, n, bavard=bavard, **kw)
            for titre, ok, detail in ESSAIS[nom](F):
                echecs += not ok
                print("%-6s %-9s %s : %s" % ("ok" if ok else "ÉCHEC", nom, titre, detail), flush=True)
        print("\n%s" % ("tout passe" if not echecs else "%d échec(s)" % echecs))
        return 1 if echecs else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
