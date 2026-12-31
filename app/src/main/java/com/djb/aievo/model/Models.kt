package com.djb.aievo.model

import com.google.gson.annotations.SerializedName

/** Data classes matching the AI EVO backend JSON responses. */

data class BrainInfo(
    val provider: String = "",
    val model: String = ""
)

data class MemoryStats(
    val entries: Int = 0,
    val by_kind: Map<String, Int> = emptyMap(),
    val corrections: Int = 0,
    val backend: String = ""
)

data class Evolution(
    val version: String = "",
    val cycles_run: Int = 0,
    val skills_learned: Int = 0,
    val corrections_recorded: Int = 0,
    val last_forecast: String = ""
)

data class MemoryEntry(
    val id: String = "",
    val text: String = "",
    val kind: String = "",
    val source: String = "",
    val created_at: Double = 0.0
)

data class StatusResponse(
    val brain_provider: String = "",
    val brain_model: String = "",
    val convergence_factor: Int = 0,
    val evolution: Evolution = Evolution(),
    val memory: MemoryStats = MemoryStats(),
    val skills: Int = 0
)

data class MemoryResponse(
    val stats: MemoryStats = MemoryStats(),
    val recent: List<MemoryEntry> = emptyList()
)

data class ThinkRequest(
    val prompt: String,
    val use_memory: Boolean = true
)

data class ThinkResponse(
    val cycle_id: String = "",
    val response: String = "",
    val provider: String = "",
    val model: String = "",
    val sources: List<Any> = emptyList(),
    val skill_applied: String? = null,
    val grounded: Boolean = false
)

data class Command(
    val id: String = "",
    val device_id: String = "",
    val type: String = "",
    @SerializedName("payload")
    val payload: Map<String, Any> = emptyMap(),
    val status: String = "pending",
    val result: String = "",
    val created_at: Double = 0.0
)

data class CommandsResponse(val commands: List<Command> = emptyList())

data class AckRequest(
    val command_id: String,
    val status: String = "executed",
    val result: String = ""
)

data class AckResponse(val acknowledged: Command? = null)

data class Device(
    val device_id: String = "",
    val name: String = "",
    val platform: String = "",
    val last_seen: Double = 0.0,
    val status: String = "offline"
)

data class DevicesResponse(val devices: List<Device> = emptyList())

data class RegisterDeviceRequest(
    val device_id: String,
    val name: String = "",
    val platform: String = "android"
)

data class ApiResult<T>(
    val success: Boolean,
    val data: T? = null,
    val error: String = ""
)
