"""
xcviz.gpu_shaders -- GLSL for the xc-viz GPU backend.

Adapted from xcompute-client's raster-vertex.glsl / raster-fragment.glsl so
the look (illumination, shine, saturation, selection highlight, transparency)
matches the native client. The style.h bitfield is inlined as GLSL constants
(the client injects it across CPU/GPU compilations; here we carry our own copy).

xc-viz extensions, clearly marked in-source:
  * per-cell attributes (centroid at location 5, region id at location 6)
    plus clip/region uniforms, so the crinkle clip and region filter are
    evaluated on the GPU with whole-element semantics;
  * a 1x1 white texture bound for the TEXTURE_RGBA branch so it stays inert.

Everything else -- HasStyle, MVP via VIEW_PROJECTION, DISPLACEMENTS/ANIMATE,
point-size logic, illumination(nv_global), shine(), Enhance(), saturation mix,
SELECTED/PULSING/BLINKING -- follows the attached shaders verbatim.
"""

from __future__ import annotations

# port of style.h (only the bits these shaders consult)
_STYLE_CONSTS = """
const uint VARYING_COLOR   = 1U;
const uint UNIFORM_COLOR   = 2U;
const uint NORMAL_COLOR    = 4U;
const uint TEXTURE_RGBA    = 8U;
const uint RED_MASK        = 16U;
const uint ALPHA_MASK      = 32U;
const uint SELECTED        = 512U;
const uint HOVER_OVER      = 1024U;
const uint POINTS          = 2048U;
const uint LINES           = 4096U;
const uint FILL            = 8192U;
const uint PERSPECTIVE     = 16384U;
const uint VECTORFIELD     = 32768U;
const uint DISPLACEMENTS   = 65536U;
const uint ANIMATE         = 131072U;
const uint VIEW_PROJECTION = 33554432U;
const uint TRANSPARENT     = 67108864U;
const uint PULSING         = 134217728U;
const uint BLINKING        = 268435456U;
const uint SHADED          = 536870912U;
"""

VERTEX_SRC = """#version 330 core
uniform uint style;
uniform mat4 M;
uniform mat4 VP;
uniform float width;
uniform float time;
uniform float scale;
uniform ivec2 resolution;

// per-vertex input attributes (locations per raster-vertex.glsl)
layout(location = 0) in vec3 positions;
layout(location = 1) in vec4 colors;
layout(location = 2) in vec3 normals;
layout(location = 3) in vec3 tcoords;
layout(location = 4) in vec3 displacements;

// xc-viz extension: per-cell attributes for GPU-side crinkle clip / region
layout(location = 5) in vec3 centroids;   // cell centroid, global space
layout(location = 6) in float regions;    // element region id (-1 = none)

uniform vec3 u_clip_origin;
uniform vec3 u_clip_normal;
uniform float u_clip_active;
uniform float u_region_sel;
uniform float u_region_active;

out VS_OUT {
    vec4 color;
    vec3 tcoord;
    vec3 normal;
} vs_out;

const float PI = 3.141592653;
""" + _STYLE_CONSTS + """
//HAS STYLE attribute ?
bool HasStyle(uint s){ return bool(style & s); }

void main(void){
    vec4 position = vec4(positions,1.f);
    mat4 MVP = HasStyle(VIEW_PROJECTION) ? VP * M : M;
    if (HasStyle(DISPLACEMENTS)) // add displacement or velocity component
    {
        float tau = HasStyle(ANIMATE) ? (.5 + .5*sin(time)) : 1.;
        gl_Position = MVP * (position + tau * vec4(displacements,0.f));
    }
    else
    {
        gl_Position = MVP * position;
        //position effects
        if (HasStyle(ANIMATE) )
        {
            gl_Position.y += -4.f * sin(3*PI*time) / float(resolution.y);
        }
    }

    // xc-viz extension: crinkle clip + region filter, evaluated per CELL.
    // The predicate reads the cell centroid, so it is constant across a
    // cell's vertices: a rejected cell collapses wholly outside the clip
    // volume -- whole elements vanish, no sliced triangles (crinkle).
    bool keep = true;
    if (u_clip_active > 0.5)
        keep = keep && dot(u_clip_normal, centroids - u_clip_origin) >= 0.0;
    if (u_region_active > 0.5)
        keep = keep && abs(regions - u_region_sel) < 0.5;
    if (!keep)
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);

    vs_out.color = colors;
    vs_out.tcoord = tcoords;
    vs_out.normal = normals;

    //point size as a function of orthographic/perspective
    if (HasStyle(POINTS))
    {
        float psize = width;
        if (HasStyle(PERSPECTIVE))
            {
            psize *= 0.2*scale/gl_Position.z;
            }
        gl_PointSize = max(min(psize, 16), .25f);
    }
}
"""

FRAGMENT_SRC = """#version 330 core
uniform uint style;
uniform mat4 VP;
uniform sampler2D tex;
uniform vec4 fillcolor;
uniform float alpha;
uniform float time;
uniform float saturation;
uniform float shading;
uniform float specular;

in VS_OUT {
    vec4 color;
    vec3 tcoord;//[0,1]
    vec3 normal;//global space
} fs_in;

out vec4 outColor;

const vec3 LightSource = vec3(0,0,1);//physical global space
const float PI = 3.1415926f;
const float amplitude = 0.125f;
const float gamma = 2.2f;
const float diffusion = 0.25f;
const vec4 highlight_color = vec4(.188,.549,.776,1);//xcBlue
""" + _STYLE_CONSTS + """
//HAS STYLE attribute ?
bool HasStyle(uint s){ return bool(style & s); }

vec4 Enhance(vec4 col, float amp){
    float exponent = 1/(1.f + (gamma - 1)*amp);//color saturation exponent comes from the color intensity
    return vec4(pow(col.r, exponent), pow(col.g, exponent), pow(col.b, exponent), col.a);
}

float illumination(vec3 nv_global)
{
    return max(diffusion, (1 + shading * dot(nv_global, LightSource)));
}

float shine(vec3 nv_global)
{
    vec3 reflection = LightSource - 2.*dot(LightSource, nv_global) * nv_global;//global space
    reflection = (VP * vec4(reflection,0)).xyz;//screen space
    reflection /= length(reflection);//normalize to [0,1]
    return specular * max(0.f,  dot(vec3(0,0,1), reflection) );//screen space
}

//MAIN
void main(void){
    float rms = length(fs_in.normal);
    vec3 nv_global = fs_in.normal / rms;

    outColor = fs_in.color;

    if (HasStyle(UNIFORM_COLOR))
        outColor = fillcolor;

    if (HasStyle(NORMAL_COLOR))
    {
        if (rms == 0.f)
            outColor.a = 0;
        else
            outColor.rgb = abs(nv_global);
    }

    if (HasStyle(TEXTURE_RGBA))
        outColor = textureLod(tex, fs_in.tcoord.xy, 0.0);

    if (HasStyle(RED_MASK))
        outColor = Enhance(fillcolor * outColor.r, rms);

    if (HasStyle(ALPHA_MASK))
        outColor = Enhance(fillcolor * outColor.a, rms);

    outColor.rgb = saturation*outColor.rgb + (1.f - saturation) * vec3(.5);

    if (HasStyle(TRANSPARENT))
    {
        outColor.a *= alpha;// * (alpha - .3*abs(screenNormal.w));
        if (HasStyle(HOVER_OVER))
            outColor.a += amplitude;
    }
    else if (HasStyle(HOVER_OVER))//opaque must use color
    {
        outColor += amplitude;
    }

    if (HasStyle(SELECTED)){
        outColor += highlight_color * amplitude;
        outColor = Enhance(outColor, amplitude);
    }

    if (HasStyle(SHADED) && rms!=0.f && HasStyle(VIEW_PROJECTION))
    {
        //shading is computed in global space
        outColor.rgb *= illumination(nv_global);
        outColor.rgb += shine(nv_global);
    }

    if (HasStyle(PULSING | SELECTED)){
        float c = sin(PI*time);
        outColor.rgb += amplitude*c*c*fillcolor.rgb;
    }

    if (HasStyle(BLINKING))
    {
        float c = (1-cos(2*PI*time));
        outColor.a *= c*c*c*c;
    }
}
"""
