package com.djb.aievo.viewmodel

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.djb.aievo.api.AievoApi
import com.djb.aievo.api.ServiceLocator
import com.djb.aievo.model.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlin.math.abs

/** Holds device identity + the live state exposed to the UI. */
class AievoViewModel(
    private val deviceId: String,
    private val initialBaseUrl: String
) : ViewModel() {

    private var api: AievoApi = ServiceLocator.createApi(initialBaseUrl)

    private val _baseUrl = MutableStateFlow(initialBaseUrl)
    val baseUrl: StateFlow<String> = _baseUrl.asStateFlow()

    private val _connected = MutableStateFlow(false)
    val connected: StateFlow<Boolean> = _connected.asStateFlow()

    private val _status = MutableStateFlow<StatusResponse?>(null)
    val status: StateFlow<StatusResponse?> = _status.asStateFlow()

    private val _memory = MutableStateFlow<MemoryResponse?>(null)
    val memory: StateFlow<MemoryResponse?> = _memory.asStateFlow()

    private val _commands = MutableStateFlow<List<Command>>(emptyList())
    val commands: StateFlow<List<Command>> = _commands.asStateFlow()

    private val _thinkResult = MutableStateFlow<ThinkResponse?>(null)
    val thinkResult: StateFlow<ThinkResponse?> = _thinkResult.asStateFlow()

    private val _log = MutableStateFlow<String>("")
    val log: StateFlow<String> = _log.asStateFlow()

    init {
        registerAndHeartbeat()
        pollCommands()
    }

    fun setBaseUrl(url: String) {
        _baseUrl.value = url
        api = ServiceLocator.createApi(url)
        registerAndHeartbeat()
        refresh()
    }

    /** Register the device, then send a heartbeat; flag connectivity. */
    fun registerAndHeartbeat() {
        viewModelScope.launch {
            runCatching {
                api.registerDevice(RegisterDeviceRequest(deviceId, "Android AI EVO", "android"))
            }.onSuccess {
                _log.value = "تم تسجيل الجهاز: $deviceId"
            }.onFailure { e -> _log.value = "فشل التسجيل: ${e.message}" }

            runCatching { api.heartbeat(deviceId) }
                .onSuccess { _connected.value = true }
                .onFailure { _connected.value = false }
        }
    }

    fun refresh() {
        viewModelScope.launch {
            runCatching { api.status() }
                .onSuccess { _status.value = it }
                .onFailure { _connected.value = false }
            runCatching { api.memory() }
                .onSuccess { _memory.value = it }
                .onFailure { /* non-fatal */ }
        }
    }

    /** Poll pending commands; execute (acknowledge) each one — the
     *  "auto-update on command" behaviour. */
    fun pollCommands() {
        viewModelScope.launch {
            runCatching { api.pollCommands(deviceId) }
                .onSuccess {
                    _commands.value = it.commands
                    for (cmd in it.commands) {
                        // Execute the command locally (apply update / sync),
                        // then acknowledge the server.
                        val result = executeCommand(cmd)
                        runCatching {
                            api.acknowledge(AckRequest(cmd.id, "executed", result))
                        }
                    }
                    _commands.value = emptyList()
                    refresh()
                }
                .onFailure { /* server offline; retry later */ }
        }
    }

    /** Hook for applying a command's payload. Default: record + return a note. */
    private fun executeCommand(cmd: Command): String {
        return when (cmd.type) {
            "UPDATE" -> "تم تطبيق تحديث: ${cmd.payload["version"] ?: "غير محدد"}"
            "SYNC" -> "تم تشغيل المزامنة"
            "PULL_STATE" -> "تم سحب الحالة المعتمدة"
            "NEW_TASK" -> "تم استلام مهمة جديدة"
            else -> "تم تنفيذ أمر: ${cmd.type}"
        }
    }

    fun think(prompt: String) {
        viewModelScope.launch {
            runCatching { api.think(ThinkRequest(prompt, true)) }
                .onSuccess { _thinkResult.value = it }
                .onFailure { _thinkResult.value = ThinkResponse(response = "خطأ: ${it.message}") }
        }
    }

    val deviceId: String get() = deviceId

    companion object {
        fun factory(context: Context): ViewModelProvider.Factory {
            return object : ViewModelProvider.Factory {
                @Suppress("UNCHECKED_CAST")
                override fun <T : ViewModel> create(modelClass: Class<T>): T {
                    val id = DeviceId.get(context)
                    val url = BuildConfigUrl.get(context)
                    return AievoViewModel(id, url) as T
                }
            }
        }
    }
}

/** Stable per-install device id, persisted in SharedPreferences. */
object DeviceId {
    private const val KEY = "aievo_device_id"
    fun get(context: Context): String {
        val prefs = context.getSharedPreferences("aievo", Context.MODE_PRIVATE)
        prefs.getString(KEY, null)?.let { return it }
        val id = "android-" + LongToString()
        prefs.edit().putString(KEY, id).apply()
        return id
    }

    private fun LongToString(): String {
        val t = System.currentTimeMillis()
        return t.toString(16) + "-" + abs(t % 100000).toString(16)
    }
}

/** Reads the backend base URL from the generated BuildConfig field. */
object BuildConfigUrl {
    fun get(context: Context): String {
        return try {
            com.djb.aievo.BuildConfig.AIEVO_BASE_URL
        } catch (e: Exception) {
            "http://10.0.2.2:8000/"
        }
    }
}
