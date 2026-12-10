# Second écran (v0.9) — état réel

## Ce qui existe
- **Flux d'écran + contrôle** PC → téléphone/navigateur via le Hub : l'agent capture un moniteur existant
  (`mss` + JPEG), le Hub relaie en secours (fps ≤ 15, qualité et échelle configurables : `{"t":"stream","fps":10,"quality":55,"scale":0.6,"monitor":1}`).
  C'est le mode **miroir** (le téléphone affiche un écran déjà existant).
- **Signalisation WebRTC** : les messages `{"t":"signal", ...}` sont relayés tels quels entre l'agent et les clients
  (offer / answer / ICE). Le Hub ne transporte la vidéo en JPEG que quand WebRTC direct n'est pas établi.
- Les capacités de l'agent (`caps.virtual_display`, `caps.monitors`) sont exposées dans `/api/devices`.

## Ce qui reste à faire (non réalisable sans driver)
Le **bureau étendu** (le téléphone devient un écran supplémentaire de Windows) exige un **pilote d'affichage
indirect (IDD, Indirect Display Driver)** : c'est du code noyau/UMDF signé, avec un SDK dédié (Windows Driver Kit).
Il n'a pas pu être écrit ni testé ici. Marche à suivre :

1. Reprendre ScreenBridge (ton projet ; je n'ai trouvé aucun dossier `ScreenBridge` dans `Desktop\projets`, donne-moi son chemin)
   ou partir de l'exemple Microsoft `IddSampleDriver` / `Virtual-Display-Driver` (MIT).
2. Le pilote expose un moniteur virtuel ; l'agent le voit alors dans `mss.monitors` et le streame comme n'importe quel écran
   (`monitor` = son index) — **aucun changement côté Hub ni mobile** : le mode « étendu » est simplement un moniteur de plus.
3. Passer `caps.virtual_display = True` dans `agent.py` quand le pilote est installé ; régler la résolution
   via l'API IDD (modes d'affichage) selon `{"t":"stream", "res":[w,h]}` (à ajouter).
4. Remplacer le relais JPEG par WebRTC (aiortc côté agent, libwebrtc côté Android) pour la latence et pour
   que la vidéo ne transite plus par le Pi.
5. Connexion USB : `adb reverse tcp:8000 tcp:8000` fait passer le Hub (et la signalisation) par le câble.
