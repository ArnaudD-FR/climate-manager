// SPDX-License-Identifier: MIT
/**
 * Climate Manager Panel — WebSocket client wrapper.
 *
 * Thin typed wrapper over hass.connection that maps every backend
 * climate_manager/* command to a method call.  All mutating methods return
 * the Promise from sendMessagePromise so callers can show success/error toasts.
 */

import type {
  Hass,
  ClimateConfig,
  StatusPayload,
  RoomConfig,
  PersonConfig,
  DailyProgram,
  ZoneConfig,
  TRVAlignmentEntry,
  CloudPolling,
  BoilerConfig,
  PresencePeriodKind,
  AbsenceSetback,
} from "./types.js";

export class WsClient {
  constructor(private readonly hass: Hass) {}

  /** Return the full merged runtime config. */
  getConfig(): Promise<ClimateConfig> {
    return this.hass.connection.sendMessagePromise<ClimateConfig>({
      type: "climate_manager/get_config",
    });
  }

  /** Return the current coordinator status snapshot. */
  getStatus(): Promise<StatusPayload> {
    return this.hass.connection.sendMessagePromise<StatusPayload>({
      type: "climate_manager/get_status",
    });
  }

  /** Update default temperatures for all four period modes. */
  setPeriodTemperatures(
    temperatures: Record<string, number>,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_period_temperatures",
      temperatures,
    });
  }

  /** Replace the global time program (all 7 day keys required). */
  setTimeProgram(program: DailyProgram): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_time_program",
      program,
    });
  }

  /** Reset period temperatures to backend defaults. */
  resetPeriodTemperatures(): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/reset_period_temperatures",
    });
  }

  /**
   * Create a new custom zone. Resolves with the new zone id and ZoneConfig.
   */
  createZone(name: string): Promise<{
    zone_id: string;
    name: string;
    mode: string;
    time_program: DailyProgram;
  }> {
    return this.hass.connection.sendMessagePromise<{
      zone_id: string;
      name: string;
      mode: string;
      time_program: DailyProgram;
    }>({
      type: "climate_manager/create_zone",
      name,
    });
  }

  /**
   * Delete a custom zone. Rooms revert to Default Zone on the backend.
   */
  deleteZone(zoneId: string): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/delete_zone",
      zone_id: zoneId,
    });
  }

  /**
   * Rename a zone. Pass zoneId="default" to rename the Default Zone.
   */
  renameZone(zoneId: string, name: string): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/rename_zone",
      zone_id: zoneId,
      name,
    });
  }

  /**
   * Enable or disable pre-heat for a zone (Phase 12 GAP-01).
   * Pass zoneId="default" for the Default Zone or a UUID for custom zones.
   */
  setZonePreheat(
    zoneId: string,
    enabled: boolean,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_zone_preheat",
      zone_id: zoneId,
      enabled,
    });
  }

  /**
   * Set the heating mode for a zone. Same enum as global_mode.
   */
  setZoneMode(zoneId: string, mode: string): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_zone_mode",
      zone_id: zoneId,
      mode,
    });
  }

  /**
   * Replace the time program for a zone (all 7 day keys required).
   */
  setZoneTimeProgram(
    zoneId: string,
    program: DailyProgram,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_zone_time_program",
      zone_id: zoneId,
      program,
    });
  }

  /**
   * Reset a zone's time program to a named target (see websocket.py).
   */
  resetZoneTimeProgram(
    zoneId: string,
    target: string,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/reset_zone_time_program",
      zone_id: zoneId,
      target,
    });
  }

  /** Sparse-merge a config delta into a specific room. */
  setRoomConfig(
    roomId: string,
    config: Partial<RoomConfig>,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_room_config",
      room_id: roomId,
      config,
    });
  }

  /** Sparse-merge a config delta into a specific person. */
  setPersonConfig(
    personId: string,
    config: Partial<PersonConfig>,
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_person_config",
      person_id: personId,
      config,
    });
  }

  /**
   * Subscribe to coordinator status push events.
   * Returns Promise<unsubscribe fn> — store and call on disconnect.
   * Not resubscribed by the library after a reconnect: the panel does it
   * (ClimateManagerPanel.refresh), retrying a failure.
   */
  subscribeStatus(
    callback: (status: StatusPayload) => void,
  ): Promise<() => void> {
    return this.hass.connection.subscribeMessage<StatusPayload>(
      callback,
      { type: "climate_manager/subscribe_status" },
      { resubscribe: false },
    );
  }

  /**
   * Set or remove the Matter entities paired with a (cloud) entity.
   * Pass an empty array for matterEntityIds to remove the mapping
   * (D-01 sparse — absent key = no mapping).
   */
  setMatterMapping(
    entityId: string,
    matterEntityIds: string[],
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_matter_mapping",
      entity_id: entityId,
      matter_entity_ids: matterEntityIds,
    });
  }

  /** Return the vendors' auto-detected Matter pairing suggestions. */
  suggestMatterMappings(): Promise<Record<string, string[]>> {
    return this.hass.connection
      .sendMessagePromise<{ mappings: Record<string, string[]> }>({
        type: "climate_manager/suggest_matter_mappings",
      })
      .then((r) => r.mappings);
  }

  /** How early pre-heat may start before the return from an absence. */
  setPreheatReturn(maxLeadMinutes: number): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_preheat_return",
      max_lead_minutes: maxLeadMinutes,
    });
  }

  /** Enable or disable TRV offset auto-alignment globally. */
  setAlignmentConfig(enabled: boolean): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_alignment_config",
      enabled,
    });
  }

  /**
   * Set the controlled boiler, or clear it (entity_id null). Omitted
   * fields take the backend defaults.
   */
  setBoilerConfig(
    config: BoilerConfig | { entity_id: null },
  ): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/set_boiler_config",
      ...config,
    });
  }

  /**
   * Create (no periodId) or replace a presence / absence period.
   * personIds undefined = everyone.
   */
  setPresencePeriod(period: {
    periodId?: string;
    kind: PresencePeriodKind;
    start: string;
    end: string;
    personIds?: string[];
    setback?: AbsenceSetback;
  }): Promise<{ success: boolean; period_id: string }> {
    return this.hass.connection.sendMessagePromise<{
      success: boolean;
      period_id: string;
    }>({
      type: "climate_manager/set_presence_period",
      ...(period.periodId ? { period_id: period.periodId } : {}),
      kind: period.kind,
      start: period.start,
      end: period.end,
      ...(period.personIds ? { person_ids: period.personIds } : {}),
      ...(period.setback ? { setback: period.setback } : {}),
    });
  }

  /** Remove a presence / absence period. */
  deletePresencePeriod(periodId: string): Promise<{ success: boolean }> {
    return this.hass.connection.sendMessagePromise<{ success: boolean }>({
      type: "climate_manager/delete_presence_period",
      period_id: periodId,
    });
  }

  /** Return per-TRV alignment status for the TRV Auto-Alignment card. */
  getAlignmentStatus(): Promise<{
    trvs: TRVAlignmentEntry[];
    cloud_polling: CloudPolling[];
  }> {
    return this.hass.connection.sendMessagePromise<{
      trvs: TRVAlignmentEntry[];
      cloud_polling: CloudPolling[];
    }>({
      type: "climate_manager/get_alignment_status",
    });
  }
}
