package com.djb.aievo.api

import com.djb.aievo.model.*
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.Query

/** Retrofit interface mirroring the AI EVO backend endpoints. */
interface AievoApi {

    @GET("status")
    suspend fun status(): StatusResponse

    @GET("brain")
    suspend fun brain(): BrainInfo

    @GET("memory")
    suspend fun memory(): MemoryResponse

    @POST("think")
    suspend fun think(@Body body: ThinkRequest): ThinkResponse

    @GET("commands/poll")
    suspend fun pollCommands(@Query("device_id") deviceId: String): CommandsResponse

    @POST("commands/ack")
    suspend fun acknowledge(@Body body: AckRequest): AckResponse

    @POST("devices/register")
    suspend fun registerDevice(@Body body: RegisterDeviceRequest): Device

    @POST("devices/heartbeat")
    suspend fun heartbeat(@Query("device_id") deviceId: String): Device

    @GET("devices")
    suspend fun devices(): DevicesResponse
}
