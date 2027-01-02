/**
 * The modelled avatars' files and the node names the app drives
 * (`avatarModels.tsx`). `?url` keeps them out of every chunk: each GLB is a
 * same-origin static file fetched when its body is first shown in Walk.
 */
import type { VehiclePresetId } from './vehicle'
import minerUrl from './models/miner.glb?url'
import ugAdt45Url from './models/ug-adt-45t.glb?url'
import ugAdt60Url from './models/ug-adt-60t.glb?url'
import rdt40Url from './models/rdt-40t.glb?url'

export const MINER_MODEL_URL: string = minerUrl
export const VEHICLE_MODEL_URLS: Readonly<Record<VehiclePresetId, string>> = {
  UG_ADT_45T: ugAdt45Url,
  UG_ADT_60T: ugAdt60Url,
  RDT_40T: rdt40Url,
}

/** hidden in the CAB view (the camera sits inside them) */
export const CAB_NODE = 'Cab'
export const CAB_GLASS_NODE = 'CabGlass'
/** wheel pivots, turned about their own +X */
export const WHEEL_NODE = /^Wheel_[FR][LR](_Inner)?$/
