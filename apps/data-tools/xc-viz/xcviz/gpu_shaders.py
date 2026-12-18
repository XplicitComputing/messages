"""
xcviz.gpu_shaders -- GLSL ES 3.00 shaders for the xc-viz WebGL frontend.

Adapted from xcompute-client's raster-vertex.glsl / raster-fragment.glsl so
the look (illumination, shine, saturation, selection highlight, transparency)
matches the native client. The style.h bitfield is inlined as GLSL constants
(the client injects it across CPU/GPU compilations; here we carry our own copy).

Retargeting deltas from the desktop-GL originals (semantics untouched):
  * ``#version 300 es`` + precision header -- WebGL2 / GLSL ES 3.00 target;
  * interface blocks flattened to plain varyings (vColor/vTCoord/vNormal);
  * integer literals in mixed-type arithmetic explicitly typed as floats
    (ESSL 3.00 forbids the implicit int<->float conversions desktop GLSL
    allows); values are identical, so the look is unchanged;
  * attribute locations are NOT declared in-source: they are bound explicitly
    at link time from ATTRIBUTE_LOCATIONS below, so driver quirks around
    layout qualifiers cannot desynchronize CPU and GPU.

Both sources compile clean under the reference glslangValidator (ESSL 3.00);
tests/test_xcviz.py exercises it automatically when the tool is on PATH.

xc-viz extensions, clearly marked in-source:
  * per-element attributes (centroid at location 5, region id at location 6)
    plus clip/region uniforms, so the crinkle clip and region filter are
    evaluated on the GPU with whole-element semantics;
  * a box-clip uniform triple alongside the plane, so a full xcviz.clip.ClipSet
    (plane AND box conjunction) runs on the GPU exactly as the desktop app's
    ClipSet did -- a rejected element collapses wholly outside the clip volume
    instead of being sliced;
  * a 1x1 white texture bound for the TEXTURE_RGBA branch so it stays inert.

Everything else -- HasStyle, MVP via VIEW_PROJECTION, DISPLACEMENTS/ANIMATE,
point-size logic, illumination(nv_global), shine(), Enhance(), saturation mix,
SELECTED/PULSING/BLINKING -- follows the attached shaders verbatim.

The browser fetches these sources (and the style bit values) from /api/env:
this module is the single source of truth for both; nothing is duplicated in
JavaScript.
"""

from __future__ import annotations

# attribute locations bound at link time (order per raster-vertex.glsl);
# location 5/6 are the xc-viz extension attributes
ATTRIBUTE_LOCATIONS = {
    "positions": 0,
    "colors": 1,
    "normals": 2,
    "tcoords": 3,
    "displacements": 4,
    "centroids": 5,     # xc-viz extension: owning-element centroid [m]
    "regions": 6,       # xc-viz extension: element region id (-1 = none)
}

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

_PRELUDE = """#version 300 es
precision highp float;
precision highp int;
"""

VERTEX_SRC = _PRELUDE + """
uniform uint style;
uniform mat4 M;
uniform mat4 VP;
uniform float width;
uniform float time;
uniform float scale;
uniform ivec2 resolution;

// per-vertex input attributes (locations bound from ATTRIBUTE_LOCATIONS)
in vec3 positions;
in vec4 colors;
in vec3 normals;
in vec3 tcoords;
in vec3 displacements;

// xc-viz extension: per-element attributes for GPU-side crinkle clip / region
in vec3 centroids;   // owning-element centroid, global space [m]
in float regions;    // element region id (-1 = none)

uniform vec3 u_clip_origin;
uniform vec3 u_clip_normal;
uniform float u_clip_active;
// xc-viz extension: box half of a ClipSet conjunction (xcviz.clip.ClipBox)
uniform vec3 u_clip_box_lo;
uniform vec3 u_clip_box_hi;
uniform float u_clip_box_active;
uniform float u_region_sel;
uniform float u_region_active;

out vec4 vColor;      // flattened from the client's VS_OUT block
out vec3 vTCoord;
out vec3 vNormal;     // global space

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
            gl_Position.y += -4.f * sin(3.f*PI*time) / float(resolution.y);
        }
    }

    // xc-viz extension: crinkle clip + region filter, evaluated per ELEMENT.
    // The predicates read the element centroid (ClipPlane/ClipBox.keeps in
    // SI meters), so they are constant across an element's triangles: a
    // rejected element collapses wholly outside the clip volume -- whole
    // elements vanish, no sliced triangles (crinkle). Quads fan-split into
    // two triangles share one centroid, hence stay conformal as a unit.
    bool keep = true;
    if (u_clip_active > 0.5)
        keep = keep && dot(u_clip_normal, centroids - u_clip_origin) >= 0.0;
    if (u_clip_box_active > 0.5)
        keep = keep && all(greaterThanEqual(centroids, u_clip_box_lo))
                      && all(lessThanEqual(centroids, u_clip_box_hi));
    if (u_region_active > 0.5)
        keep = keep && abs(regions - u_region_sel) < 0.5;
    if (!keep)
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);

    vColor = colors;
    vTCoord = tcoords;
    vNormal = normals;

    //point size as a function of orthographic/perspective
    if (HasStyle(POINTS))
    {
        float psize = width;
        if (HasStyle(PERSPECTIVE))
            {
            psize *= 0.2*scale/gl_Position.z;
            }
        gl_PointSize = max(min(psize, 16.f), .25f);
    }
}
"""

FRAGMENT_SRC = _PRELUDE + """
uniform uint style;
uniform mat4 VP;
uniform sampler2D tex;
uniform vec4 fillcolor;
uniform float alpha;
uniform float time;
uniform float saturation;
uniform float shading;
uniform float specular;

in vec4 vColor;       // flattened from the client's VS_OUT block
in vec3 vTCoord;      //[0,1]
in vec3 vNormal;      //global space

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
    float exponent = 1.f/(1.f + (gamma - 1.f)*amp);//color saturation exponent comes from the color intensity
    return vec4(pow(col.r, exponent), pow(col.g, exponent), pow(col.b, exponent), col.a);
}

float illumination(vec3 nv_global)
{
    return max(diffusion, (1.f + shading * dot(nv_global, LightSource)));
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
    float rms = length(vNormal);
    vec3 nv_global = vNormal / rms;

    outColor = vColor;

    if (HasStyle(UNIFORM_COLOR))
        outColor = fillcolor;

    if (HasStyle(NORMAL_COLOR))
    {
        if (rms == 0.f)
            outColor.a = 0.f;
        else
            outColor.rgb = abs(nv_global);
    }

    if (HasStyle(TEXTURE_RGBA))
        outColor = textureLod(tex, vTCoord.xy, 0.0);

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
        float c = (1.f-cos(2.f*PI*time));
        outColor.a *= c*c*c*c;
    }
}
"""


def style_bits_dict() -> dict:
    """The style.h bit values as a JSON-safe name->int mapping.

    Served to the browser via /api/env so the frontend never carries its own
    copy of the bitfield (single source of truth, xcviz.style_bits).
    """
    from . import style_bits as sb
    bits = {k: v for k, v in vars(sb).items()
            if not k.startswith("_") and isinstance(v, int) and k != "XC_STYLE_VERSION"}
    return {"XC_STYLE_VERSION": sb.XC_STYLE_VERSION, **bits}
