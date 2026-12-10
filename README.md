# Luciole²

Lumières de vélo qui se parlent. Un essaim de petites unités (M5Stack NanoC6 et ruban de LED SK6812, ou carte Luciole) qui se découvrent par radio ESP-NOW longue portée, sans coordinateur ni réseau, et qui montrent d'un coup d'œil si on roule seul ou ensemble. Première sortie : Critical Mass de Bruxelles, 30 octobre 2026, avec les Merveilleux Fous Roulants.

| Dossier | Contenu |
|---|---|
| `firmware/` | Firmware ESP-IDF, une image par puce, nombre de LED en configuration. Voir `firmware/README.md`. |
| `web/` | Site public https://lucioles.limn-labs.xyz, publié par GitHub Pages à chaque push sur `main` : présentation, installation par USB depuis le navigateur (ESP Web Tools), page du maître `maitre/` (scènes : équipes, vote, jauge), page de réglage `luciole/` (luminosité, nombre de LED, nom, essai du ruban, sur ordinateur et Android), simulation. |
| `sim/` | Simulation d'un Critical Mass : 20 000 vélos, 1 000 lucioles, mêmes règles que le firmware. Un fichier HTML, à ouvrir tel quel. |

Documentation du projet : wiki Outline, collection Luciole² (journal, décisions, architecture et contrat radio, matériel).

## Installer une luciole

Ouvrir https://lucioles.limn-labs.xyz dans Chrome ou Edge sur un ordinateur, brancher la luciole en USB, choisir le nombre de LED, cliquer sur Installer. Les mises à jour se font de la même façon.

En local, sans GitHub Pages : compiler (`firmware/README.md`), puis

```bash
python3 web/build.py --local          # assemble web/firmware/ (binaires, manifeste d'installation)
python3 -m http.server 8766 --directory web
```

Web Serial exige HTTPS ou `localhost` : pour flasher depuis un autre poste, il faut passer par la page publiée.

## Régler une luciole sans la reflasher

https://lucioles.limn-labs.xyz/luciole/ : la page se connecte à la luciole branchée en USB et lui demande son état deux fois par seconde (commande `status`). On y règle la luminosité (`set strip_max`), le nombre de LED (`leds N`) et le nom (`name`), on lance une onde, on allume le ruban en blanc pour le vérifier. Elle dit quelles lucioles sont entendues autour et, sur la carte Luciole, où en est la batterie. Chaque réglage est confirmé par l'état que la luciole renvoie, pas par l'envoi de la commande.

La liaison USB est dans `web/lien.js` : Web Serial sur ordinateur, et sur Android WebUSB avec sa propre couche CDC (le Web Serial de Chrome Android ne sait pas ouvrir un appareil USB). Les autres réglages du firmware restent accessibles par la console (`firmware/console.sh`, commandes dans `firmware/README.md`). L'ancienne page de mise au point (graphes, enregistrement CSV avec GPS, profils) est dans l'historique git, jusqu'au commit `401f307`.

## Faire évoluer le firmware sans casser l'essaim

Le contrat radio v1 (`firmware/main/luciole.h`, section « Contrat radio ») fixe le canal, le mode longue portée, le cycle de 2,5 s et le format des trames. Une luciole déjà distribuée doit rester membre de l'essaim : les nouveaux champs vont en fin de trame, les octets inconnus sont ignorés, la trame d'onde ne se remplace jamais. Le rendu (arc-en-ciel, cœur, couleurs, onde) est local et change librement. Vérifier les changements d'échelle dans `sim/index.html` avant de flasher.

## Licence

Luciole² est publié sous [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr) : réutilisation et modification libres avec attribution, partage à l'identique, pas d'usage commercial. Texte complet dans `LICENSE`.
