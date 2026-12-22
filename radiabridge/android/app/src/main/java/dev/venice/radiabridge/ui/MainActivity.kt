package dev.venice.radiabridge.ui

import android.Manifest
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import dev.venice.radiabridge.data.ReadingBus
import dev.venice.radiabridge.service.BridgeService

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
                    val latest by ReadingBus.latest.collectAsState()
                    Column(
                        Modifier.fillMaxSize().padding(24.dp),
                        verticalArrangement = Arrangement.Center,
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text("RadiaBridge", style = MaterialTheme.typography.headlineSmall)
                        Spacer(Modifier.height(16.dp))
                        Text(
                            latest?.let { "%.2f uSv/h   %.0f CPM".format(it.doseUsvH, it.cpm) }
                                ?: "no reading",
                            style = MaterialTheme.typography.titleLarge,
                        )
                        Spacer(Modifier.height(24.dp))
                        Button(onClick = {
                            startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                        }) { Text("Grant notification access") }
                        Spacer(Modifier.height(8.dp))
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
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = {
                            startService(
                                Intent(this@MainActivity, BridgeService::class.java)
                                    .setAction(BridgeService.ACTION_RESET),
                            )
                        }) { Text("Reset dose") }
                        Spacer(Modifier.height(24.dp))
                        Text(
                            "Disconnect Nothing X first. The watch serves one phone.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}
