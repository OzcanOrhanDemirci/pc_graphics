// Scene 14 "Motor": what the host and the OptiX programs (device/motor.cu) share. An electric car's traction motor,
// taken apart by the mouse wheel. Every part is one GAS (assets/motor/gen/<id>.pmsh, millimetres, modelled where it
// sits in the assembled motor), its copies instances whose transforms the take-apart sequence writes every frame.
// Nothing is baked onto the parts, because they move: they are path traced live in a studio whose own light is
// computed once at load. A surface carries no tool-mark texture: each triangle knows the process that made it (the
// lathe's axis and feed, the cutter's radius and path) and the marks are computed at the hit, filtered to the pixel's
// footprint, so they stay true at any closeness and turn into anisotropic gloss far away.
#pragma once
#include "scenes/motor/motor_words_shared.h"
#include "shared/display.h"
#include "shared/vec.h"

#if !defined(__CUDACC_RTC__)
#include <optix_types.h>
#endif

#define MT_MAX_LIGHTS 12
#define MT_PHASES 32          // the sub-pixel sequence's length (Halton 2, 3)
#define MT_PROBE 128
#define MT_ROOM_N 96          // the studio's light: texels a side of each of its six faces
#define MT_RAMP 9             // the colours of a film's own scale for the field

// tools/motor/pmesh.py's tables, the same order
enum MMat {
    M_AL_CAST, M_AL_WROUGHT, M_STEEL, M_STEEL_BEARING, M_CERAMIC, M_ESTEEL, M_COPPER_WIRE, M_COPPER, M_TIN, M_MAGNET,
    M_PA66_GF, M_PPS, M_ARAMID, M_RUBBER_BLACK, M_RUBBER_GREEN, M_HV_ORANGE, M_ZINC_FLAKE, M_BLACK_OXIDE, M_STAINLESS,
    M_EPOXY, M_GRANITE, M_PAINT_YELLOW, M_LABEL, M_COUNT
};
enum MProc {
    P_PLAIN, P_TURNED, P_FACE_MILLED, P_GROUND, P_CAST, P_BLASTED, P_SHEET_FACE, P_SHEET_STACK, P_CUT_EDGE, P_WIRE,
    P_WELD, P_MOULDED, P_PAPER, P_PLATED, P_COATED, P_ROLLED_THREAD, P_SINTERED, P_BORED, P_DRILLED, P_POLISHED, P_COUNT
};

// how a face was made (pmesh.py's face record)
struct MFace {
    int material, process;
    float3 origin, axis, xdir;
    float p[6];
    unsigned int seed;
};

// a material as the light sees it, before its process's marks
struct MMaterial {
    float3 f0;                // the reflectance facing it (metals), or of the base's gloss (0.04 .. for the others)
    float3 f82;               // its tint near grazing (1 1 1: plain Schlick)
    float3 albedo;            // the diffuse share (0 for metals)
    float rough;              // the base gloss's alpha without marks
    float coat;               // a clear film over it: its reflectance facing (0: none)
    float coatRough;          // the film's alpha
    float3 film;              // what the film lets through, once each way
};

struct MPart {
    const float3* pos;
    const unsigned int* nrm;  // octahedral, 2 x 16 bits
    const float2* uv;         // millimetres along and across (wires, welds), or null
    const uint3* idx;
    const unsigned short* face;   // per triangle: its face
    const MFace* faces;
    const float3* keyPos;     // a winding's twist: keys x verts, or null
    const unsigned int* keyNrm;
    unsigned int verts;
    int keys;
};

#define MI_HIDDEN 1u
#define MI_BENDS 2u           // it trembles with the stator (everything that does not turn)
#define MI_OUTER 4u           // .. on the housing's side: the sleeve slides in it on two o-rings, the motion jumps there
#define MI_LEGS 8u            // a hairpin: past the middle of its crown the current runs back
#define MI_TIPS 16u           // a weld: two bars' tips side by side, the current in through one and out through the other
#define MI_ROD 64u            // a cable: straight along its own z
#define MI_BARREL 32u         // a rotor pack: the paint line along the finished rotor
#define MI_STAGE 128u         // the bench: the hall's, not the motor's
#define MT_CELLS 24           // the ring in cells of two teeth
#define MT_MODES 16
#define MT_BODIES 8
struct MInst {
    int part;
    unsigned int flags;
    float now[12];            // the part's space to the world, this frame and the last
    float last[12];
    float key, keyLast;       // the twist, 0 .. keys - 1
    float field[12];          // the part's space to the frame its field was computed in (the stator's, the rotor's)
    int role;                 // 0 none, 1 stator steel, 2 rotor steel, 3 magnet, 4 a conductor, 5 three of them side by side
    float skew;               // a rotor pack's own angle (radians)
    int phase;                // a conductor's phase, 0 U, 1 V, 2 W ..
    float sense;              // .. and which way it runs for a positive current: +1 towards +z (in the first leg, the tip at -x)
    int tag;                  // the copy's number in its part (a slot, a magnet)
    int heat;                 // the temperatures it takes (MotorParams::heat), -1: none
    int group;                // the part's number in the parts list (what is under the cursor)
};

// one body of the heat network: where its layer of the temperature texture lies in the assembled motor (mm)
struct MHeat {
    float r0, rs, z0, zs;     // texel = (r - r0) * rs + 0.5, (z - z0) * zs + 0.5
};

// a trembling body as the eye may just miss it: where the motor's frame lies for it now, its length and its reach (mm)
struct MBody {
    float to[12];
    float z0, z1, r0, r1;
    int outer;
};

// an area light: a rectangle, one sided (towards n = u x v), softer at its rim like a diffuser
struct MLight {
    float3 c, u, v, n;        // centre, half sides
    float3 le;                // radiance at its middle
    float area;
    float soft;               // the rim's share that falls off, 0 .. 1
    float power;              // for choosing among them
};

// a line of light in the hall, already on the picture: pixels, the distance to the eye at its ends
struct MSeg {
    float2 a, b;
    float za, zb;
    float width;
    float3 color;
};

struct MotorParams {
    OptixTraversableHandle handle;
    unsigned int width, height;
    float4* hdr;              // the picture, linear
    float4* accum;            // the capture path's running sum
    uchar4* output;
    const float4* bloom;
    unsigned int* pick;       // one word a pixel: the instance seen (0xffffffff: none)

    float3 eye, U, V, W;      // a pixel's ray: W + U * x + V * y
    float3 prevEye, prevU, prevV, prevW;
    float pixelAngle;
    float2 jitter;
    float footScale;          // the footprint marks are filtered to, in pixels
    unsigned int frame;       // turns the samples; the capture path counts its passes with it
    int spp, bounces, sorting;
    int dlss;                 // write the guides (1), or add to accum (0)
    int accumulated;          // samples a pixel already in accum
    unsigned long long gColor, gAlbedo, gSpecular, gNormal, gRough, gDepth, gMotion, gHitT;

    const MPart* parts;
    const MInst* insts;
    const MMaterial* materials;

    // the studio: a box, its faces' irradiance computed at load (6 x N x N), lit by rectangles
    float3 roomLo, roomHi;
    float3 roomAlbedo[6];     // x-, x+, y- (floor), y+, z-, z+
    float4* roomE;
    float roomGain;           // all the lamps turned up or down together: their computed light with them
    MLight lights[MT_MAX_LIGHTS];
    int nLights;
    float3 ambient;           // what a path cut short still gathers

    // surface textures: slopes and their variances (x: across, y: along), tiling
    unsigned long long texBlast, texCast, texGrain, texFloor;
    float texBlastMm, texCastMm, texGrainMm, texFloorMm;

    // what is computed, shown on the metal: 0 the metal alone, 1 the magnetic field (and the currents), 2 the stress, 3 the
    // temperature.
    // The field is 30 rotor steps of half a degree (then it repeats, turned), each a raster of radius x angle over one
    // pole: tex[0] stator steel, [1] rotor steel, [2] magnets (Bx, By in tesla, A in mWb/m); the stress one raster
    int view;
    unsigned long long fieldTex[3], fieldWas[3]; // (and the picture shown before, while the load changes)
    float fieldMix;           // how much of the one before is still there, 1 .. 0
    int fieldFlip, fieldFlipWas;   // 1: the mirror picture, that of the same motor braking
    unsigned long long stressTex;   // the stress at 18,000 rpm: von Mises, or with the next its three parts
    unsigned long long stressFitTex;             // the press fit's alone, at rest (sxx, syy, sxy); 0: not there
    float rotorAngle;         // radians from the position the field's step 0 is computed at
    float rotorTurned;        // how far it has turned since the last frame: the field's picture on the stator goes with it
    float packSkew[4];
    float phaseNow[3];        // the phase currents over their peak, -1 .. 1
    float phaseLevel;         // .. and how strongly a conductor shows its current in the field's view
    float phaseWay[3];        // .. and how far each has pushed its charge along the wire, -1 .. 1: what the light's bands do
    float bandLen, bandWay;   // the bands' distance and how far they swing to either side (mm); 0: an even light
    float stressScale;        // (speed / 18000 rpm) squared
    float bTop, sTop;         // the colours' upper ends: tesla, MPa
    float lineStep;           // flux between two lines (mWb/m)
    float* value;             // one number a pixel: the quantity shown there (< 0: none)

    // the motor at work: its currents and its warmth on the metal itself, and the temperatures as a view of their own (3)
    float running;            // 0 standing .. 1: how much of it shows
    float ampLevel;           // the copper's light, of the present current
    float phaseSteady;        // 0 the light pulses with the current .. 1 its mean (too quick for the eye)
    const MHeat* heat;
    int nHeat;
    unsigned long long heatTex;   // layered: radius x length along the axis, a layer a body; degrees C
    float heatLo, heatHi;     // the colours' ends (C)
    float warmLo, warmHi;     // the metal's own warmth: none .. full (C)

    // the trembling: a few shapes over one cell (radius x angle, a layer a shape; radial and tangential, micrometres) and how
    // much of each every cell takes at this instant. The parts themselves stay as they are: the eye's rays are moved
    // against the displacement instead, so whatever they meet is seen bent, bolts and wires alike
    unsigned long long bendTex;
    int nBend;                // shapes, 0: nothing trembles
    float bendR0, bendRs;     // a radius to its row, as far as the sleeve's wall (bendIn rows) ..
    float bendJ, bendOs;      // .. and from the housing's bore outwards, in the rows after them
    int bendIn;
    float bendScale, bendScaleLast;   // millimetres seen for one micrometre
    float bend[MT_CELLS * MT_MODES], bendLast[MT_CELLS * MT_MODES];
    float bendZ0, bendZ1;     // full as far as here, faded out there (the end shields hold the ring)
    float bendTop;            // the colours' ends in view 4 (micrometres, radial)
    MBody bodies[MT_BODIES];
    int nBodies;

    // how the stator is held, before and after (view 5): the section across the axis, divided by the upright plane through it. In
    // each half what sits in the housing's bore stands turned about the axis, as one piece, by that half's own angle; the
    // eye's rays are turned back against it. A line of paint runs over the joint: where it breaks, the stator has moved
    int hold;
    float3 axisAt;            // a point of the motor's axis (it runs along the world's x)
    float holdNow[2], holdWas[2];   // radians as seen, this frame and the last: 0 left of the plane, 1 right of it
    float holdMark[2];        // where the lines of paint stand, from the upright (radians)

    // a section: the motor's parts are gone where they lie beyond every one of these planes (one: a half, two: a wedge),
    // their cut faces closed. What is seen whole through it (the turning parts in a wedge) goes with the hall's things
    int cut, nCut;
    float3 cutN[2];           // out of the kept side, in the world
    float cutD[2];

    // the outline of the car it drives, drawn on the floor (its rear axle under the motor), and what is near the eye
    const MSeg* segs;
    int nSegs;
    float* depth;             // how far each pixel's surface is (along the view)
    float carGlow;            // its brightness, 0: none
    float wheelAngle;         // how far the car's wheels have turned
    float* probe;             // MT_PROBE distances round the eye, for walking without entering anything

    float exposure, bloomStrength, vignette, saturation, contrast;
    float lampSeen;           // how bright a lamp stands in the picture itself against the light it gives: less beside a section

    // a film's own ground: what the eye itself sees where no part stands. 0: the hall; 1: instead of its corners and its floor a soft pool
    // of light behind the motor, groundHi at its middle, groundLo where it has died away (radiances): a studio's lamp on the wall behind,
    // which goes along with the eye, a little brighter to some sides than to others, so that the turning is seen. The metal reflects the
    // hall as ever
    float ground, groundGain;
    float3 groundHi, groundLo;
    float groundAt;                 // the side it is brightest to (radians from +z towards +x)
    float2 groundMid;               // the pool's middle on the picture (-1 .. 1, y up) ..
    float3 groundReach;             // .. and how far it reaches: aside, upwards, downwards (the picture's half sides)

    // a scan: beyond the plane (scanN . p > scanD, in the world) the motor's parts show view2, before it view; on the border
    // a thin line of light, scanLine strong
    int scanOn, view2;
    float3 scanN;
    float scanD, scanLine;

    // a film's own look of the field (view 1), 1: its colours are `fieldRamp`'s (what the metal gives off, evenly spaced over 0 .. bTop) and
    // the conductors of the section keep their copper and show the current as everywhere else in the film, one light for both its ways.
    // fieldGain: how strong the field stands, so that it can grow out of the magnets; fieldOver: how much of its picture lies over the
    // metal, 0 .. 1 (its lines are there as soon as it has any). 0: the scene's look, nothing of this is looked at
    int fieldOwn;
    float fieldGain, fieldOver;
    float3 fieldRamp[MT_RAMP];

    // a film's words (motor_words_shared.h); with none shown `words` is 0 and nothing of this is looked at
    OptixTraversableHandle words;
    const MWord* word;
    const MPage* page;
    int nPages, wordsStand;   // wordsStand: some of them stand free, with a side behind
    float4* wordLight;        // the lamps' irradiance on the pages, grid after grid
    int wordLightN;
    const float4* wordLayer;  // what the eye sees of the pages: radiance times coverage, coverage
    const float3* wordTaps;   // MT_WORD_TAPS places round a pixel's middle, their weights
    float4* wordHdr;          // the picture with the words in it
    int wordX, wordY;         // the part of it they stand in begins here
    int debug;
    unsigned int* badCount;
    unsigned int layout;      // sizeof(MotorParams): the device program checks it agrees
};

// what the screen shows of a radiance (after the exposure), in linear light
HD float3 developed(float3 c, float contrast, float saturation) {
    c = agx(fmaxf3(c, make_float3(0, 0, 0)));
    // AgX alone is pale and flat: a gentle S about the middle, and colour
    c = make_float3(powf(fmaxf(c.x, 0.0f), contrast), powf(fmaxf(c.y, 0.0f), contrast), powf(fmaxf(c.z, 0.0f), contrast));
    const float Y = luminance709(c);
    return fmaxf3(make_float3(Y, Y, Y) + (c - make_float3(Y, Y, Y)) * saturation, make_float3(0, 0, 0));
}
