// Scene 2 "Fener": launch parameters and scene records shared by the host and the device programs (fener.cu).
// Two fixed shots and a lamp that only turns: what does not move is baked once per shot at load, at S fixed
// sub-pixel positions (the same in every frame); each frame adds only what moves (the beams, the sea).
// RGB (no spectral rendering: nothing in this scene disperses light).
#pragma once
#include "shared/vec.h"

#if !defined(__CUDACC_RTC__)
#include <optix_types.h>
#endif

#define FENER_MAX_MESHES 64
#define FENER_GLOW_LEVELS 7
#define FENER_MAX_S 64            // sub-samples per pixel: 16 live, 64 for the reference
#ifndef FENER_SEA_CASCADES
#define FENER_SEA_CASCADES 3      // the waves' FFT cascades (fener_sea.h)
#endif

enum FenerMaterialKind : int {
    FK_DIFFUSE = 0,      // Lambert: terrain, bark, needles, wood, stone
    FK_LAMP_GLASS = 1,   // the lantern glazing: emits the lamp as seen through it, invisible to shadow rays
    FK_WINDOW = 2,       // the cabin's window pane: warm emitter, invisible to shadow rays
};

struct FMaterial {
    float3 albedo;
    int kind;
    float3 emission;     // linear RGB radiance added on top (window, lantern glow)
    float wrap;          // 0 Lambert, 1 fully wrapped (needles: light leaks through thin foliage)
    // a modelled tree's material (REVIZYON §9.3): the albedo's texture lends only its luminance pattern (albedo *
    // lum(texel) * lumK, lumK = 1 / its mean over the opaque texels: the hue stays the scene's); the alpha map cuts it
    unsigned long long albedoTex;   // cudaTextureObject_t, 0 none
    unsigned long long alphaTex;    // one channel, a coverage chain (orman_assets.cpp); 0 opaque
    float alphaCutoff;
    float texelArea;     // texels of the albedo's (or the alpha's) level 0: the ray cone's level of detail
    float lumK;
    float far;           // > 0: the far mountains (art): their fog-sky light's gain, occluded over FenerParams.farAoM
};

struct FMesh {           // one bottom-level geometry (an island, a tree variant, the lighthouse ...)
    const float3* pos;
    const float3* nrm;   // per vertex
    const uint3* idx;
    const unsigned char* mat;   // material per triangle
    const float2* uv;    // per vertex, or null (no textured material on it)
};

struct FInstance {       // object-to-world 3x4 (rows) and the mesh it places
    float4 r0, r1, r2;
    int mesh;
    float scale;         // uniform: the ray cone into the mesh's space
    int pad[2];
};

struct FCamera {
    float3 pos, right, up, fwd;  // orthonormal
    float tanHalfX, tanHalfY;
};

// One fixed shot, baked at load (both shots are kept, so the cut is instant).
struct FBakeView {
    FCamera cam;
    float exposure;
    float4* stat;                // per pixel: rgb the light that does not move (pixel average, fogged), w the moonlit
                                 // fog's in-scatter (times moonE)
    float4* lamp;                // per pixel 2 pairs: rgb the beam's light on what the pixel sees (every constant in),
                                 // w the lamp azimuth it needs; times the beams' azimuth profile each frame
    unsigned long long* sea;     // per pixel: bit j set when sub-sample j sees the sea
    unsigned long long* seaVis;  // per pixel 3 masks: bit j set when sea sub-sample j sees the moon, the lamp, the window
    unsigned short* depth;       // per pixel S: distance to sub-sample j's first hit, log-encoded
    unsigned int* vis;           // per pixel nv / 32 words: the lamp's visibility of the fog samples (bit j * K + k)
    float* leak;                 // per pixel: the lantern's omni leak scattered in the fog (times lampColor)
    float4* mstat;               // the flat sea's mirror image (mW x mH, see mirrorDir): rgb the light that does not
                                 // move, fogged from the water up, with the moon's in-scatter in that fog; w the
                                 // distance from the water to what it reflects
    float4* mlamp;               // 2 pairs per mirror pixel, as lamp
    unsigned short* mdepth;      // per mirror pixel S: distance from the water to sub-ray j's hit, log-encoded
    unsigned int* mvis;          // per mirror pixel nvm / 32 words: the lamp's visibility of its fog samples
    float* mleak;                // per mirror pixel: the lantern's leak scattered in the fog above the water
    float mAz0, mAzHalf;         // the mirror image's middle azimuth and half width (rad)
    float4* gdepth;              // per pixel: distance and normal of the sub-sample nearest the centre (debug views)
};

struct FenerParams {
    // ---- frame buffers
    unsigned int width, height;
    float4* seaL;                        // this frame's sea (pixel average, fogged)
    float4* mirrorL;                     // this frame's mirror image (rgb), w the reflected distance (mstat.w)
    unsigned int mW, mH;                 // the mirror image's size
    float mElMax;                        // its top elevation (rad); rows are denser near the horizon (el ~ v^2)
    float4* hdr;                         // linear image (input to glow and the final pass)
    float4* emissive;                    // the bright bits only (narrow glow source)
    const float4* glowWide;              // half-res results of the glow pyramids
    const float4* glowNarrow;
    uchar4* output;
    float time;                          // seconds: waves, beam rotation

    // ---- the fixed sampling (the same pattern in every pixel and every frame)
    unsigned int S;                      // sub-samples per pixel (a (0,2)-net, sub[])
    unsigned int nv;                     // fog samples per pixel for the beams (S * K, K = nv / S, multiple of 32)
    unsigned int nm;                     // fog samples per pixel for the moon (bake)
    unsigned int nvm, nmm;               // the same for the mirror image (per mirror pixel: beams, moon)
    unsigned int nsky, nwin;             // per sub-sample: fog-sky rays, window points (bake)
    unsigned int bakeY0;                 // first row of this bake launch
    float covBias;                       // a needle card's coverage read this many levels above a sub-sample's own
                                         // (the pixel's reach: 0.5 log2 S + 0.6)
    float lampConeR;                     // art: the lamp's radius as a shadow ray's cone sees it (m; the lens)
    float2 sub[FENER_MAX_S];
    FBakeView v;                         // the shot being drawn (or baked)

    // ---- scene
    OptixTraversableHandle handle;
    FMesh meshes[FENER_MAX_MESHES];
    const FInstance* instances;          // indexed by optixGetInstanceIndex
    const FMaterial* materials;

    // ---- lights
    float3 moonDir;                      // towards the moon
    float moonCosMax;                    // cos of the drawn disc radius (art: larger than the real 0.26 deg)
    float3 moonE;                        // moonlight irradiance on a perpendicular surface (RGB)
    float3 moonDisc;                     // radiance of the disc as drawn in the sky
    float3 lampPos;
    float lampPhi;                       // beam azimuth (rad): 0 = towards -z
    float lampI;                         // peak intensity of a beam
    float beamW, beamWv, beamTilt;       // azimuth width, elevation width, elevation tilt (rad)
    float spillK, spillWv, spillTilt;    // weak wide downward lobe (art)
    float lampLeak;                      // omnidirectional light of the lantern
    float lampSurfK;                     // art: gain of the lamp's light on surfaces (the fog has its own, volBeamScale)
    float lampGlassBase, lampGlassK;     // lantern glazing radiance: base + K * (intensity towards the viewer / peak)
    float3 lampColor;
    float lampClear;                     // the lamp's shadow rays stop this far from it (m): the lantern's mullions, sharp
                                         // planes from a point, would cut the turning beam into stripes; a real lens is wide
    float3 winCorner, winU, winV, winN;  // cabin window: emits along winN
    float3 winRadiance;

    // ---- atmosphere
    float fogRho0, fogH, fogHaze;        // height fog: sigma(y) = rho0 * exp(-y / H) + haze * exp(-y / hazeH)  (1/m)
    float fogHazeH;                      // the haze's scale height (m): distance pales the far ranges
    // far mist at the mountains' feet, in the bake only (REVIZYON 10.2): density * ramp(r) * exp(-(y - top(x, z)) / height)
    float mistDensity, mistHeight, mistTop, mistTopVar, mistR0, mistR1, mistNoise, mistScale;
    float fogGround, fogGroundH;         // ground mist: + ground * exp(-y / groundH)
    // the far mountains (art, REVIZYON 10.3): the moon is behind them, so their relief comes from the fog-sky light
    // occluded over a long reach (gullies dark, shoulders open), an optional soft key from above, and snow
    float farAoM;                        // the sky light's occlusion reach on far terrain (m)
    float3 farKeyDir;                    // towards the key (normalised)
    float farKeyK, farKeySoft;           // its irradiance in units of moonE; its cone's half-angle (rad)
    float3 farSnow;                      // snow's albedo
    float snowFrom, snowFade, snowVar, snowScale;   // the snow line (m), its soft band (+-m), its variation (+-m) over snowScale (m)
    float snowNy0, snowNy1;              // snow thins out on slopes whose normal's y falls from ny1 to ny0
    float3 fogAmbient;                   // moonlit multiple scattering, radiance of an infinitely deep fog (RGB)
    float fogAmbientHalo, fogAmbientG;   // forward-scattering share and asymmetry of the ambient around the moon
    float3 nightSky;                     // radiance of the clear sky above the fog
    float3 waterDeep;                    // radiance of the water body seen through the surface
    float moonGlintK;                    // art: the moon's path on the sea
    float lampGlintK;                    // art: the lantern's streak on the sea (its glazing's radiance times this area, m^2)
    float waterFresnelPow;               // art: the sea's reflectance F^pow (> 1: a darker body, the horizon unchanged)

    // ---- the sea's waves (fener_sea.cu: Tessendorf's FFT in cascades, as LEAN moment pyramids; REVIZYON §8)
    unsigned long long seaT0[FENER_SEA_CASCADES];   // texture objects over the undisplaced grid (wrap, normalised):
    unsigned long long seaT1[FENER_SEA_CASCADES];   // T0 = (l Dx, l Dz, J sx, J sz), T1 = (J sx^2, J sz^2, J sx sz, J)
    float seaInvPatch[FENER_SEA_CASCADES];          // 1 / the cascade's patch (m)
    float seaTailVar;                    // slope variance per axis of the waves shorter than the finest cascade
    float seaSlickScale, seaSlickMin, seaSlickMax;  // art: static calm streaks scaling the short waves (m, factors)
    unsigned long long mirrorTex;        // the mirror image's mip pyramid (normalised, clamped)
    float mirrorRoughK;                  // the rough reflection's lookup: footprint per sigma of slope

    // ---- fog light
    float volBeamScale, volBeamCap;      // art: in-scattered beam light gain and soft ceiling
    float volMoonScale;
    float moonAureole, moonAureoleG;     // art: the aureole, a high haze's lobe around the moon behind the fog (share, g)
    float beamPhaseG, beamPhaseHalo;     // beam phase: HG(g) mixed with a sharper forward lobe (share)

    // ---- display
    float glowWideK, glowNarrowK;
    float glowThreshold;                 // exposed luminance where the narrow glow starts
    float vignette;
    float3 gradeLift;                    // the cool lift in the blacks (added after the filmic curve)
    const float* blueNoise;              // 128 x 128, a fixed dither (no frame index)
    int view;                            // 0 final, 1 surface only, 2 fog only, 3 depth, 4 normals
};
