// Scene 14 "Motor": the parts as the scripts under tools/motor wrote them (assets/motor/gen/<id>.pmsh and .json):
// their surfaces, where their copies stand in the assembled motor, and what the scene says about them.
#pragma once
#include "core/json.h"
#include "scenes/motor/motor_shared.h"

#include <array>
#include <string>
#include <vector>

using Mat34 = std::array<float, 12>;   // row-major, rigid

Mat34 mulMat(const Mat34& a, const Mat34& b);   // a after b
Mat34 identity34();
Mat34 translation34(float3 t);
Mat34 rotation34(float3 axis, float angle, float3 about);   // radians, about a point

struct MotorMeshCPU {
    std::vector<float3> pos;
    std::vector<unsigned int> nrm;
    std::vector<float2> uv;            // empty when the file carries only zeros
    std::vector<uint3> idx;
    std::vector<unsigned short> face;
    std::vector<MFace> faces;
    int keys = 0;
    std::vector<float3> keyPos;
    std::vector<unsigned int> keyNrm;
};

struct MotorPartInfo {
    std::string id, file, group;
    std::string name[2], material[2], process[2], fit[2], note[2];   // Turkish, English
    float massG = 0.0f;
    std::vector<Mat34> places;         // the copies, in the motor's own space (one identity when it has one)
    bool world = false;                // the stage: already in the world's space, never taken apart
    float3 lo{0, 0, 0}, hi{0, 0, 0};
    Json meta;                         // everything the script wrote
};

// every part in the folder, by id; false: none
bool listParts(const std::string& dir, std::vector<MotorPartInfo>& out, std::string& error);
bool readMesh(const std::string& path, MotorMeshCPU& m, std::string& error);
unsigned int octEncode(float3 n);
