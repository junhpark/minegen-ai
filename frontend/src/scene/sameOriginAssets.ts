import { useGLTF } from '@react-three/drei'

/**
 * Hardening M2 — the other library default that names another host.
 *
 * `useGLTF` hands a Draco-compressed GLB to a decoder it downloads from a
 * public CDN. The backend writes no Draco GLB, so that decoder is never
 * requested (the browser e2e runs with every other origin blocked and
 * recorded). This makes "never requested" a property of the application
 * instead of a property of its data: the decoder path is a same-origin dead
 * end, so such a file would fail to load here — visibly, at once — instead of
 * waiting on a host a closed network cannot reach.
 *
 * Module-level and idempotent: evaluated once, when the canvas module is
 * first imported, before any GLB is requested (the path is read when a
 * loader is configured, not when this runs).
 */
export const NO_EXTERNAL_DRACO_DECODER = '/__no-external-draco-decoder__/'

useGLTF.setDecoderPath(NO_EXTERNAL_DRACO_DECODER)
