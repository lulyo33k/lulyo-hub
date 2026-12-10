// Lulyo Mobile (Android, Kotlin + Jetpack Compose).
// Écrans : connexion au Hub -> liste des PC -> Remote Control (voir l'écran, souris, clavier, verrouillage).
// NON COMPILÉ NI TESTÉ : le SDK Android / Java ne sont pas installés sur la machine de développement.
package app.lulyo.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.*
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject

/** Cookies de session conservés en mémoire (le Hub utilise un cookie HttpOnly). */
class MemoryCookies : CookieJar {
    private val store = HashMap<String, List<Cookie>>()
    override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) { store[url.host] = cookies }
    override fun loadForRequest(url: HttpUrl) = store[url.host] ?: emptyList()
}

class Hub(val base: String) {
    val http: OkHttpClient = OkHttpClient.Builder().cookieJar(MemoryCookies()).build()
    private val json = MediaType.parse("application/json")

    fun login(user: String, pass: String): Boolean {
        val body = RequestBody.create(json, JSONObject().put("username", user).put("password", pass).toString())
        return http.newCall(Request.Builder().url("$base/api/auth/login").post(body).build()).execute().use { it.isSuccessful }
    }

    fun devices(): List<Pair<Int, String>> {
        http.newCall(Request.Builder().url("$base/api/devices").build()).execute().use { r ->
            val arr = JSONArray(r.body()!!.string())
            return (0 until arr.length()).map { arr.getJSONObject(it) }
                .filter { it.getString("kind") == "pc" && it.getBoolean("online") }
                .map { it.getInt("id") to it.getString("name") }
        }
    }

    fun remote(id: Int, onFrame: (Bitmap) -> Unit): WebSocket {
        val req = Request.Builder().url(base.replace("http", "ws") + "/api/remote/$id/ws").build()
        return http.newWebSocket(req, object : WebSocketListener() {
            override fun onMessage(ws: WebSocket, bytes: ByteString) {
                BitmapFactory.decodeByteArray(bytes.toByteArray(), 0, bytes.size())?.let(onFrame)
            }
        })
    }
}

fun WebSocket.input(e: JSONObject) { send(JSONObject().put("t", "input").put("e", e).toString()) }

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { MaterialTheme(colorScheme = darkColorScheme()) { App() } }
    }
}

@Composable
fun App() {
    val scope = rememberCoroutineScope()
    var hub by remember { mutableStateOf<Hub?>(null) }
    var devices by remember { mutableStateOf<List<Pair<Int, String>>>(emptyList()) }
    var selected by remember { mutableStateOf<Int?>(null) }
    var url by remember { mutableStateOf("http://192.168.1.10:8000") }
    var user by remember { mutableStateOf("") }
    var pass by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }

    when {
        hub == null -> Column(Modifier.padding(24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("LULYO HUB", style = MaterialTheme.typography.headlineMedium)
            OutlinedTextField(url, { url = it }, label = { Text("Adresse du Hub") })
            OutlinedTextField(user, { user = it }, label = { Text("Utilisateur") })
            OutlinedTextField(pass, { pass = it }, label = { Text("Mot de passe") })
            Text(error)
            Button(onClick = {
                scope.launch {
                    val h = Hub(url)
                    val ok = withContext(Dispatchers.IO) { runCatching { h.login(user, pass) }.getOrDefault(false) }
                    if (ok) { devices = withContext(Dispatchers.IO) { h.devices() }; hub = h } else error = "Connexion refusée"
                }
            }) { Text("Connexion") }
        }
        selected == null -> Column(Modifier.padding(24.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Mes PC en ligne", style = MaterialTheme.typography.titleLarge)
            devices.forEach { (id, name) -> Button(onClick = { selected = id }) { Text(name) } }
        }
        else -> RemoteScreen(hub!!, selected!!) { selected = null }
    }
}

@Composable
fun RemoteScreen(hub: Hub, deviceId: Int, onBack: () -> Unit) {
    var frame by remember { mutableStateOf<Bitmap?>(null) }
    var size by remember { mutableStateOf(androidx.compose.ui.unit.IntSize(1, 1)) }
    val ws = remember { hub.remote(deviceId) { frame = it } }
    DisposableEffect(Unit) {
        ws.send(JSONObject().put("t", "stream").put("on", true).put("fps", 10).put("quality", 55).put("scale", 0.6).toString())
        onDispose { ws.send(JSONObject().put("t", "stream").put("on", false).toString()); ws.close(1000, null) }
    }
    Column {
        Row(Modifier.padding(8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = onBack) { Text("Retour") }
            Button(onClick = { ws.send(JSONObject().put("t", "lock").toString()) }) { Text("Verrouiller") }
            Button(onClick = { ws.input(JSONObject().put("k", "key").put("key", "playpause")) }) { Text("Lecture/Pause") }
        }
        frame?.let {
            Image(it.asImageBitmap(), null, Modifier.fillMaxWidth().onSizeChanged { s -> size = s }
                .pointerInput(Unit) {   // toucher = clic gauche ; appui long = clic droit
                    detectTapGestures(
                        onTap = { p -> ws.input(JSONObject().put("k", "move").put("x", p.x / size.width).put("y", p.y / size.height)); ws.input(JSONObject().put("k", "click").put("b", "left")) },
                        onLongPress = { p -> ws.input(JSONObject().put("k", "move").put("x", p.x / size.width).put("y", p.y / size.height)); ws.input(JSONObject().put("k", "click").put("b", "right")) })
                }
                .pointerInput(Unit) {   // glisser = déplacer la souris
                    detectDragGestures { c, _ -> ws.input(JSONObject().put("k", "move").put("x", c.position.x / size.width).put("y", c.position.y / size.height)) }
                })
        } ?: Text("En attente de l'écran… (active-le sur le PC : agent.py config --screen on --remote on)", Modifier.padding(16.dp))
    }
}
