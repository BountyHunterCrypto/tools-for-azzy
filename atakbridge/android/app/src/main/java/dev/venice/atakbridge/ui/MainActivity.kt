package dev.venice.atakbridge.ui

import android.Manifest
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import dev.venice.atakbridge.service.BridgeService
import dev.venice.atakbridge.tactical.MapBus

class MainActivity : ComponentActivity() {

    private val perms =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {}

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        perms.launch(
            arrayOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
                Manifest.permission.POST_NOTIFICATIONS,
            )
        )
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize()) {
                    val map by MapBus.map.collectAsState()
                    val status by MapBus.status.collectAsState()
                    Column(
                        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("AtakBridge", style = MaterialTheme.typography.headlineSmall)
                        Text("ATAK CoT -> CMF Watch Pro 3", style = MaterialTheme.typography.bodySmall)
                        Spacer(Modifier.height(12.dp))
                        val bmp = map
                        if (bmp != null) {
                            Image(
                                bitmap = bmp.asImageBitmap(),
                                contentDescription = "Tactical map",
                                modifier = Modifier.size(300.dp),
                            )
                        } else {
                            Text("no map yet - start the bridge and send CoT", style = MaterialTheme.typography.bodySmall)
                        }
                        Spacer(Modifier.height(8.dp))
                        Text("status: $status", style = MaterialTheme.typography.bodyMedium)
                        Spacer(Modifier.height(12.dp))
                        Button(onClick = {
                            ContextCompat.startForegroundService(
                                this@MainActivity,
                                Intent(this@MainActivity, BridgeService::class.java),
                            )
                        }) { Text("Start bridge") }
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = {
                            stopService(Intent(this@MainActivity, BridgeService::class.java))
                        }) { Text("Stop bridge") }
                        Spacer(Modifier.height(16.dp))
                        Text(
                            "Disconnect Nothing X first: the watch serves one phone session.\n" +
                                "CoT: UDP 6969, multicast 239.2.3.1 (unicast also accepted).\n" +
                                "Watch buttons: 1 select next, 2 screen, 3 active, 4 back.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}
