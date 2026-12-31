package com.djb.aievo.ui

import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.viewModels
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.djb.aievo.R
import com.djb.aievo.model.Command
import com.djb.aievo.model.MemoryResponse
import com.djb.aievo.model.StatusResponse
import com.djb.aievo.model.ThinkResponse
import com.djb.aievo.viewmodel.AievoViewModel
import kotlinx.coroutines.launch

class MainActivity : AppCompatActivity() {

    private val viewModel: AievoViewModel by viewModels { AievoViewModel.factory(this) }

    private lateinit var tvStatus: TextView
    private lateinit var tvBrain: TextView
    private lateinit var tvMemory: TextView
    private lateinit var tvCommands: TextView
    private lateinit var tvLog: TextView
    private lateinit var etPrompt: EditText
    private lateinit var etServerUrl: EditText
    private lateinit var tvThink: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        tvStatus = findViewById(R.id.tvStatus)
        tvBrain = findViewById(R.id.tvBrain)
        tvMemory = findViewById(R.id.tvMemory)
        tvCommands = findViewById(R.id.tvCommands)
        tvLog = findViewById(R.id.tvLog)
        etPrompt = findViewById(R.id.etPrompt)
        etServerUrl = findViewById(R.id.etServerUrl)
        tvThink = findViewById(R.id.tvThink)

        etServerUrl.setText(viewModel.baseUrl.value)

        findViewById<Button>(R.id.btnRefresh).setOnClickListener { viewModel.refresh() }
        findViewById<Button>(R.id.btnHeartbeat).setOnClickListener { viewModel.registerAndHeartbeat() }
        findViewById<Button>(R.id.btnPoll).setOnClickListener { viewModel.pollCommands() }
        findViewById<Button>(R.id.btnConnect).setOnClickListener {
            val url = etServerUrl.text.toString().trim()
            if (url.isNotEmpty()) viewModel.setBaseUrl(url)
        }
        findViewById<Button>(R.id.btnSend).setOnClickListener {
            val p = etPrompt.text.toString().trim()
            if (p.isNotEmpty()) viewModel.think(p)
        }

        // Re-poll commands when the app returns to the foreground.
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                launch {
                    viewModel.connected.collect {
                        tvStatus.text = if (it) getString(R.string.online) else getString(R.string.offline)
                    }
                }
                launch { viewModel.status.collect { renderStatus(it) } }
                launch { viewModel.memory.collect { renderMemory(it) } }
                launch { viewModel.commands.collect { renderCommands(it) } }
                launch { viewModel.thinkResult.collect { renderThink(it) } }
                launch { viewModel.log.collect { tvLog.text = it } }
                launch { viewModel.baseUrl.collect { etServerUrl.setText(it) } }
            }
        }

        viewModel.refresh()
    }

    private fun renderStatus(s: StatusResponse?) {
        if (s == null) {
            tvStatus.text = getString(R.string.offline)
            tvBrain.text = "—"
            return
        }
        tvBrain.text = "المزوّد: ${s.brain_provider} · النموذج: ${s.brain_model}\n" +
                "التقارب: ${s.convergence_factor}% · الدورات: ${s.evolution.cycles_run}"
    }

    private fun renderMemory(m: MemoryResponse?) {
        if (m == null) {
            tvMemory.text = "—"
            return
        }
        val recent = m.recent.take(5).joinToString("\n") { "• ${it.text.take(60)}" }
        tvMemory.text = "المدخلات: ${m.stats.entries} · الخلفية: ${m.stats.backend}\n$recent"
    }

    private fun renderCommands(cmds: List<Command>) {
        tvCommands.text = if (cmds.isEmpty()) {
            getString(R.string.no_commands)
        } else {
            cmds.joinToString("\n") { "• ${it.type} (${it.status})" }
        }
    }

    private fun renderThink(t: ThinkResponse?) {
        tvThink.text = t?.response ?: ""
    }
}
