#version 300 es
precision highp float;
#define MAX_NODES 204u
// Unknown Element Type (default)
//
const uint UNKNOWN = 0U;                                   // useful as a fallback / initialization value

// Dimensionality = 0
//
const uint NODE1 = 1U;                                     // a point in space

// Dimensionality = 1
//
// Line elements
const uint LINE2 = 2U;                                     // linear 2-node line: start, end
const uint LINE3 = 3U;                                     // quadratic 3-node line, start, cpoint, end
const uint LINE4 = 4U;                                     // cubic 4-node line: start, start-vec, end, end-vec
const uint SPLINE = 5U;                                    // polynomial-interpolated curve: cpoint, cpoint, ...*

// Node-Cell Dual interface (special encoding for Voronoi inverse diagram)
const uint DUAL2 = 8U;                                    // median dual node-cell 2-node fragment along a seam (edge)- special encoding: {targetNode, sourceNode, adjCell0, adjCell1,...,adjCellK}
// Circular
const uint CIRCLE2 = 10U;                                    // center, radial
const uint CENTERPOINT_ARC3 = 11U;															 // center, radial, start*, end*
const uint TANGENT_ARC2 = 12U;                               // p1, p2
const uint THREE_POINT_ARC3 = 13U;                           // p1, p2, p3
// Conic sections
const uint ELLIPSE3 = 17U;                                   // focus, major, minor
const uint PARABOLA3 = 18U;                                  // focus, directrix
const uint HYPERBOLA3 = 19U;                                // focus, directrix

// Dimensionality = 2
//
// Triangular elements
const uint TRI3 = 20U;                                     // linear 3-node triangle
const uint TRI6 = 21U;                                     // quadratic 6-node triangle
const uint TRI9 = 22U;                                     // cubic 7-node triangle
const uint TRI10 = 23U;                                    // cubic 10-node triangle
//
// Quadrilateral elements
//
const uint QUAD4 = 24U;                                    // linear 4-node quad
const uint QUAD5 = 25U;                                    // quadratic quad w central node
const uint QUAD8 = 26U;                                    // quadratic quad w/o central node
const uint QUAD9 = 27U;                                    // quadratic quadrilateral w/ central node
//
const uint PLANE3 = 28U;
const uint DISK3 = 29U;                                     // center, axis, radial

// Dimensionality = 3
//
// Tetrahedral elements
const uint TET4 = 30U;                                     // linear tetrahedron
const uint TET10 = 31U;                                    // quadratic 10-node tetrahedron
const uint TET11 = 32U;                                    // quadratic 11-node tetrahedron w/ central node
//
// Pyramid elements
const uint PYRAMID5 = 35U;                                 // linear 5-node pyramid
const uint PYRAMID13 = 36U;                                // quadratic 13-node pyramid
const uint PYRAMID14 = 37U;                                // quadratic 14-node pyramid w/ central node
//
// Prism elements
const uint PRISM6 = 40U;                                   // linear 6-node prism
const uint PRISM15 = 41U;                                  // quadratic 15-node prism
const uint PRISM18 = 42U;                                  // cubic 18-node prism w/ middle row
//
// Hexahedral elements
const uint HEX8 = 45U;                                     // linear 8-node hexahedron
const uint HEX20 = 46U;                                    // quadratic 20-node hexahedron
const uint HEX27 = 47U;                                    // cubic 27-node hexahedron
//
const uint CUBOID2 = 50U;                                     //
const uint CUBOID_ROUNDED3 = 51U;                                    //
const uint CUBOID_FRAME3 = 52U;
const uint OCTAHEDRON2 = 53U;
const uint RHOMBUS5 = 54U;

// Theoretical 3D shapes
const uint SPHERE2 = 60U;                                   // center, radial, start*, end*, ...*
const uint SPHERE_HOLLOW3 = 61U;                            // center, radial, start*, end*, ...*
const uint SPHERE_CUT3 = 62U;                               // center, radial, start*, end*, ...*
const uint SPHERE_CUT_HOLLOW4 = 63U;                               // center, radial, start*, end*, ...*
const uint DEATH_STAR4 = 64U;
const uint CAPSULE4 = 65U;                                  // center, radial, start*, end*, ...*
const uint VERTICAL_CAPSULE3 = 66U;                                  // center, radial, start*, end*, ...*
const uint SOLID_ANGLE3 = 67U;
//
const uint ELLIPSOID3 = 70U;                                // TBD
const uint PARABOLOID3 = 71U;                               // TBD
const uint HYPERBOLOID3 = 72U;                              // TBD
//
const uint CYLINDER3 = 80U;                                 // center, radial, axial
const uint CYLINDER_INFINITE3 = 81U;                          // center, radial, axial
const uint CYLINDER_ROUNDED3 = 82U;                         // center, radial, axial
const uint VESICA_SEGMENT4 = 85U;                           // center, radial, axial
//
const uint CONE3 = 90U;                                     // center, radial, axial
const uint CONE_ROUND4 = 91U;                                     // center, radial, axial
const uint CONE_CAPPED4 = 92U;
//
const uint TORUS3 = 95U;                                   // center, radial, axial, circumferential
const uint TORUS_CAPPED4 = 96U;                                   // center, radial, axial, circumferential
const uint TORUS_LINK4 = 97U;                                   // center, radial, axial, circumferential
//
const uint GYROID2 = 100U;
const uint NEOVIUS1 = 101U;
const uint LIDINOID1 = 102U;
const uint SCHWARZ_PRIMITIVE1 = 103U;
const uint SCHWARZ_DIAMOND1 = 104U;
const uint FISCHER_KOCH2 = 105U;
const uint FISCHER2 = 106U;
const uint SPLIT_P2 = 107U;
const uint LATTICE_P1 = 108U;
//
//128-999 are reserved for implicit operators (as defined in common/sdf.h)


//1000+: abstract elements (below) should exist in schematic space
// Generic blocks
const uint UNDEFINED_BLOCK0 = 1000U;
const uint UNDEFINED_BLOCK1 = 1001U;
const uint UNDEFINED_BLOCK2 = 1002U;
const uint UNDEFINED_BLOCK3 = 1003U;
const uint UNDEFINED_BLOCK4 = 1004U;
const uint GAIN2 = 1010U;
const uint MIXER3 = 1020U;
const uint MIXER4 = 1021U;
// Analog electrical
const uint VOLTAGE_SOURCE2 = 2010U;
const uint CURRENT_SOURCE2 = 2020U;
const uint RESISTOR2 = 2030U;
const uint CAPACITOR2 = 2040U;
const uint INDUCTOR2 = 2050U;
const uint SOLENOID2 = 2051U;
const uint TRANSFORMER4 = 2052U;
const uint TRANSFORMER5 = 2053U;
const uint TRANSFORMER6 = 2054U;
const uint OPAMP3 = 2100U;
const uint OPAMP5 = 2101U;
const uint OPAMP7 = 2102U;
const uint DIODE2 = 2200U;
const uint DIODE3 = 2201U;
const uint TRANSISTOR3 = 2300U;
const uint TRIODE3 = 2301U;
const uint TETRODE4 = 2302U;
const uint PENTODE5 = 2303U;

// Digital electrical
const uint SWITCH2 = 3000U;
const uint SWITCH3 = 3001U;
const uint ROTARY_SWITCH = 3009U;
const uint MULTIPLEXER = 3010U;
const uint SHIFT_REGISTER = 3011U;
const uint LOGICAL_AND3 = 3020U;
const uint LOGICAL_AND4 = 3021U;
const uint LOGICAL_AND5 = 3022U;
const uint LOGICAL_NAND3 = 3030U;
const uint LOGICAL_NAND4 = 3031U;
const uint LOGICAL_NAND5 = 3032U;
const uint LOGICAL_OR3 = 3040U;
const uint LOGICAL_OR4 = 3041U;
const uint LOGICAL_OR5 = 3042U;
const uint LOGICAL_XOR3 = 3050U;
const uint LOGICAL_XOR4 = 3051U;
const uint LOGICAL_XOR5 = 3052U;
const uint IC6 = 3201U;
const uint IC8 = 3202U;
const uint IC10 = 3203U;
const uint IC12 = 3204U;
const uint IC14 = 3205U;
const uint IC16 = 3206U;
const uint IC18 = 3207U;
const uint IC20 = 3208U;
const uint IC22 = 3209U;
const uint IC24 = 3210U;
const uint IC26 = 3211U;
const uint IC28 = 3212U;
const uint IC30 = 3213U;
const uint IC32 = 3214U;
// Thermal
const uint HEAT_EXCHANGER2 = 4010U;
const uint HEAT_REGENERATOR4 = 4020U;
const uint THERMAL_RADIATOR1 = 4030U;
const uint THERMAL_RADIATOR2 = 4031U;
// Mechanical
const uint MASS1 = 5000U;
const uint SPRING2 = 5001U;
const uint DASHPOT2 = 5002U;
const uint SHAFT2 = 5010U;
const uint MOTOR3 = 5020U;
const uint MOTOR4 = 5021U;
const uint GEAR2 = 5050U;
const uint GEAR3 = 5051U;
const uint PISTON3 = 5100U;
const uint PISTON4 = 5101U;
const uint SERVO_ACTUATOR = 5150U;
const uint LINEAR_ACTUATOR = 5160U;
// Fluidic
const uint OPEN_VESSEL1 = 6010U;
const uint OPEN_VESSEL2 = 6011U;
const uint OPEN_VESSEL3 = 6012U;
const uint CLOSED_VESSEL1 = 6015U;
const uint CLOSED_VESSEL2 = 6016U;
const uint CLOSED_VESSEL3 = 6017U;
const uint VALVE2 = 6020U;
const uint VALVE3 = 6021U;
const uint VALVE4 = 6022U;
const uint ORIFICE2 = 6028U;
const uint CHECK_VALVE2 = 6029U;
const uint NOZZLE2 = 6030U;
const uint VENTURI3 = 6035U;
const uint DIFFUSER2 = 6040U;
const uint PUMP3 = 6050U;
const uint COMPRESSOR3 = 6051U;
const uint TURBINE3 = 6060U;
const uint COMBUSTOR3 = 6070U;
const uint STRAINER2 = 6080U;
const uint FILTER2 = 6081U;
const uint LOSSY_PIPE2 = 6090U;
const uint LOSSY_BEND2 = 6091U;
const uint LOSSY_JOINT3 = 6092U;
const uint LOSSY_JOINT4 = 6093U;
// Aerodynamic
const uint NOSE2 = 7010U;
const uint FAIRING2 = 7011U;
const uint FAIRING3 = 7012U;
const uint AIRFRAME = 7020U;
const uint WING2 = 7030U;
const uint FIN2 = 7040U;
// Photonic
const uint OPTICAL_EMITTER2 = 8000U;
const uint OPTICAL_RECEIVER2 = 8001U;
const uint OPTICAL_TRANSCEIVER3 = 8002U;
const uint OPTICAL_FIBER2 = 8003U;//Note: this C file is separate (embedded) from the C++ file as the code is to be compiled by both CPU and GPU on client and server-side

//Thanks to Inigo Quilez for compiling most of these SDF functions
//https://iquilezles.org/articles/distfunctions/


#ifndef BASIC_SDF_FUNCTIONS
bool valid(float sdf, bool inside, bool outside, float tolerance) {return (inside && sdf <= tolerance) || (outside && sdf >= -tolerance);}
bool valid(float sdf, bool inside, bool outside) {return valid(sdf, inside, outside, 0.);}
float ndot(vec2 a, vec2 b ) { return a.x*b.x - a.y*b.y; }
float dot2(vec2 a) {return dot(a, a);}
float dot2(vec3 a) {return dot(a, a);}
float xc_mix(float v1, float v2, float h){return h*v1 + (1.-h)*v2;}
#define BASIC_SDF_FUNCTIONS
#endif


// ==== OPERATORS ====
const uint NO_OP = 0U;                                   // null

//unary operators
const uint INVERT = 130U;
float sdfInvert( float sdf){ return -sdf; }

const uint SHELL = 132U;
float sdfShell( float sdf, float thickness ){ return abs(sdf)-thickness; }

const uint THICKEN = 134U;
float sdfThicken( float sdf, float thickness ){ return sdf-thickness; }

const uint THIN = 135U;
float sdfThin( float sdf, float thickness ){ return sdf+thickness; }

// ---- transform operators (unary, one child) ---------------------------------
// Transforms remap the evaluation point before the child is evaluated; they are
// NOT functions of a child distance, so they do not belong in unary_operator().
// The evaluator descends into the child with the remapped point and applies the
// distance correction on the way back up. Parameters live in the node's params
// (4 x vec3), not in k:  TRANSLATE params[0..2]=t; ROTATE params[0..2]=axis(unit),
// params[3]=angle(rad), params[4..6]=pivot; SCALE params[0..2]=s;
// TRANSFORM params[0..2]=t, params[3..6]=quat(xyzw), params[7..9]=s (no pivot:
// a 13th float would not fit the 12-float node; wrap in translate if needed).
const uint TRANSLATE = 136U;
vec3 sdfTranslate( vec3 p, vec3 t ){ return p - t; }

const uint ROTATE = 137U;
// inverse (by -angle) rotation of p about unit axis through pivot (Rodrigues)
vec3 sdfRotateAxisAngle( vec3 p, vec3 axis, float angle, vec3 pivot )
{
    vec3 v = p - pivot;
    float c = cos(angle);
    float s = sin(angle);
    return v*c - cross(axis, v)*s + axis*dot(axis, v)*(1.0 - c) + pivot;
}

const uint SCALE = 138U;
vec3 sdfScalePoint( vec3 p, vec3 s ){ return vec3(p.x/s.x, p.y/s.y, p.z/s.z); }
// conservative distance correction: min|s_i| never overestimates the true
// distance (max|s_i| would let a CFL marcher step through thin features)
float sdfScaleCorrection( vec3 s ){ return min(min(abs(s.x), abs(s.y)), abs(s.z)); }

const uint TRANSFORM = 139U;
// combined TRS: local = R^-1((p - t)/s), where R is the rotation of unit
// quaternion (x,y,z,w). Forward map: world = R*(s*local) + t.
vec3 sdfTransformPoint( vec3 p, vec3 t, vec4 q, vec3 s )
{
    vec3 v = vec3((p.x - t.x)/s.x, (p.y - t.y)/s.y, (p.z - t.z)/s.z);
    // rotate by the conjugate quaternion (inverse rotation): a = -u
    vec3 a = vec3(-q.x, -q.y, -q.z);
    vec3 w = cross(a, v) + v*q.w;
    return v + 2.0*cross(a, w);
}

const uint ROUND = 140U;
//    float sdfRound(sdf3d primitive, float rad )
//    {
//        return primitive(p) - rad
//    }

const uint REVOLVE = 142U;
//    float sdfRevolve(vec3 p, sdf2d primitive, float o )
//    {
//        vec2 q = vec2( length(vec2(p.x,p.z)) - o, p.y );
//        return primitive(q)
//    }

const uint EXTRUDE = 144U;
//    float sdfExtrude(vec3 p,sdf2d primitive,float h )
//    {
//        float d = primitive(vec2(p.x,p.y))
//        vec2 w = vec2( d, abs(p.z) - h );
//        return min(max(w.x,w.y),0.0) + length(max(w,0.0));
//    }

const uint ELONGATE = 146U;
//    float sdfElongate(sdf3d primitive,vec3 p,vec3 h )
//    {
//        vec3 q = p - clamp( p, -h, h );
//        return primitive( q );
//    }
//    float sdfElongate(sdf3d primitive,vec3 p,vec3 h )
//    {
//        vec3 q = abs(p)-h;
//        return primitive( max(q,0.0) ) + min(max(q.x,max(q.y,q.z)),0.0);
//    }



//binary operators
const uint UNION = 160U;
float sdfUnion( float sdf1, float sdf2 ) { return min(sdf1,sdf2); }

const uint SMOOTH_UNION = 161U;
float sdfSmoothUnion( float sdf1, float sdf2, float radius)
{
    radius = max(radius, 1.e-2);
    return -log(exp(-sdf1/radius) + exp(-sdf2/radius))*radius;
}

const uint SUBTRACT = 162U;
float sdfSubtract( float sdf1, float sdf2 ) { return max(-sdf1, sdf2); }

const uint SMOOTH_SUBTRACT = 163U;
float sdfSmoothSubtract( float sdf1, float sdf2, float radius ) {
    radius = max(radius, 1.e-2);
    float h = clamp( 0.5 - 0.5*(sdf2+sdf1)*radius, 0.0, 1.0 );
    return xc_mix( sdf2, -sdf1, h ) + h*(1.0-h)/radius; }

const uint DIFFERENCE = 164U;
float sdfDifference( float sdf1, float sdf2){ return max(sdf1, -sdf2); }

const uint SMOOTH_DIFFERENCE = 165U;
float sdfSmoothDifference( float sdf1, float sdf2, float radius ) {
    radius = max(radius, 1.e-2);
    float h = clamp( 0.5 - 0.5*(sdf2+sdf1)*radius, 0.0, 1.0 );
    return xc_mix( -sdf2, sdf1, h ) + h*(1.0-h)/radius; }

const uint INTERSECT = 166U;
float sdfIntersect( float sdf1, float sdf2 ) { return max(sdf1, sdf2); }

const uint SMOOTH_INTERSECT = 167U;
float sdfSmoothIntersect( float sdf1, float sdf2, float radius ) {
    radius = max(radius, 1.e-2);
    float h = clamp( 0.5 - 0.5*(sdf2-sdf1)*radius, 0.0, 1.0 );
    return xc_mix( sdf2, sdf1, h ) + h*(1.0-h)/radius; }

const uint XOR = 170U;
float sdfXOR( float sdf1, float sdf2){ return max(min(sdf1, sdf2),-max(sdf1, sdf2)); }

const uint MIX = 172U;
float sdfMix(float v1, float v2, float h){ return xc_mix(v1, v2, h);}


float unary_operator(uint op, float sdf, float k)
{
    switch (op)
    {

        case INVERT :           return sdfInvert(sdf);
        case SHELL :            return sdfShell(sdf, k);
        case THIN:             return sdfThin(sdf, k);
        case THICKEN :          return sdfThicken(sdf, k);
        //case LINEAR_PATTERN :
        //case CIRCULAR_PATTERN :
        //case CYLINDRICAL_PATTERN :
        //case REVOLVE :          return sdfRevolve(sdf, );
        //case EXTRUDE :          return sdfExtrude(sdf, );
        //case ELONGATE :         return sdfElongate(sdf, );
        //case ROUND :            return sdfRound(sdf, );
        //case BEND :
        default :               return sdf;
    }
}


float binary_operator(uint op, float sdf1, float sdf2, float k)
{
    switch (op)
    {
        case UNION :            return sdfUnion(sdf1, sdf2);
        case SMOOTH_UNION :     return sdfSmoothUnion(sdf1, sdf2, k);
        case SUBTRACT :         return sdfSubtract(sdf1, sdf2);
        case SMOOTH_SUBTRACT :  return sdfSmoothSubtract(sdf1, sdf2, k);
        case DIFFERENCE :       return sdfDifference(sdf1, sdf2);
        case SMOOTH_DIFFERENCE :  return sdfSmoothDifference(sdf1, sdf2, k);
        case INTERSECT :        return sdfIntersect(sdf1, sdf2);
        case SMOOTH_INTERSECT : return sdfSmoothIntersect(sdf1, sdf2, k);
        case XOR :              return sdfXOR(sdf1, sdf2);
        case MIX :              return xc_mix(sdf1, sdf2, k);
        default :              return sdf1;
    }
}
//Note: this C file is separate (embedded) from the C++ file as the code is to be compiled by both CPU and GPU on client and server-side

//Thanks to Inigo Quilez for compiling most of these SDF functions
//https://iquilezles.org/articles/distfunctions/


#ifndef BASIC_SDF_FUNCTIONS
bool valid(float sdf, bool inside, bool outside, float tolerance) {return (inside && sdf <= tolerance) || (outside && sdf >= -tolerance);}
bool valid(float sdf, bool inside, bool outside) {return valid(sdf, inside, outside, 0.);}
float ndot(vec2 a, vec2 b ) { return a.x*b.x - a.y*b.y; }
float dot2(vec2 a) {return dot(a, a);}
float dot2(vec3 a) {return dot(a, a);}
float xc_mix(float v1, float v2, float h){return h*v1 + (1.-h)*v2;}
#define BASIC_SDF_FUNCTIONS
#endif


// ==== 3D SHAPES BELOW ====
float triangle( vec3 p, vec3 a, vec3 b, vec3 c )
{
    vec3 ba = b - a; vec3 pa = p - a;
    vec3 cb = c - b; vec3 pb = p - b;
    vec3 ac = a - c; vec3 pc = p - c;
    vec3 nor = cross( ba, ac );

    return sqrt(
            (sign(dot(cross(ba,nor),pa)) +
             sign(dot(cross(cb,nor),pb)) +
             sign(dot(cross(ac,nor),pc))<2.0)
            ?
            min( min(
                         dot2(ba*clamp(dot(ba,pa)/dot(ba, ba),0.0,1.0)-pa),
                         dot2(cb*clamp(dot(cb,pb)/dot(cb, cb),0.0,1.0)-pb) ),
                 dot2(ac*clamp(dot(ac,pc)/dot2(ac),0.0,1.0)-pc) )
            :
            dot(nor,pa)*dot(nor,pa)/dot2(nor) );
}

float quad( vec3 p, vec3 a, vec3 b, vec3 c, vec3 d )
{
    vec3 ba = b - a; vec3 pa = p - a;
    vec3 cb = c - b; vec3 pb = p - b;
    vec3 dc = d - c; vec3 pc = p - c;
    vec3 ad = a - d; vec3 pd = p - d;
    vec3 nor = cross( ba, ad );

    return sqrt(
            (sign(dot(cross(ba,nor),pa)) +
             sign(dot(cross(cb,nor),pb)) +
             sign(dot(cross(dc,nor),pc)) +
             sign(dot(cross(ad,nor),pd))<3.0)
            ?
            min( min( min(
                              dot2(ba*clamp(dot(ba,pa)/dot2(ba),0.0,1.0)-pa),
                              dot2(cb*clamp(dot(cb,pb)/dot2(cb),0.0,1.0)-pb) ),
                      dot2(dc*clamp(dot(dc,pc)/dot2(dc),0.0,1.0)-pc) ),
                 dot2(ad*clamp(dot(ad,pd)/dot2(ad),0.0,1.0)-pd) )
            :
            dot(nor,pa)*dot(nor,pa)/dot2(nor) );
}

float plane( vec3 p, vec3 n, float h )
{
    // n must be normalized
    return dot(p,n) + h;
}

//float pyramid( vec3 p, float h )
//{
//    float m2 = h*h + 0.25;
//    vec2(p.x,p.z) = abs(vec2(p.x,p.z));
//    vec2(p.x,p.z) = (p.z>p.x) ? vec2(p.z, p.x) : vec2(p.x,p.z);
//    vec2(p.x,p.z) -= 0.5;
//    vec3 q = vec3( p.z, h*p.y - 0.5*p.x, h*p.x + 0.5*p.y);
//    float s = max(-q.x,0.0);
//    float t = clamp( (q.y-0.5*p.z)/(m2+0.25), 0.0, 1.0 );
//    float a = m2*(q.x+s)*(q.x+s) + q.y*q.y;
//    float b = m2*(q.x+0.5*t)*(q.x+0.5*t) + (q.y-m2*t)*(q.y-m2*t);
//    float sdf2 = min(q.y,-q.x*m2-q.y*0.5) > 0.0 ? 0.0 : min(a,b);
//    return sqrt( (sdf2+q.z*q.z)/m2 ) * sign(max(q.z,-p.y));
//}

float triPrism( vec3 p, vec2 h )
{
    vec3 q = abs(p);
    return max(q.z-h.y,max(q.x*0.866025+p.y*0.5,-p.y)-h.x*0.5);
}
//float mexPrism( vec3 p, vec2 h )
//{
//    const vec3 k = vec3(-0.8660254, 0.5, 0.57735);
//    p = abs(p);
//    vec2(p.x,p.y) -= 2.0*min(dot(vec2(k.x, k.y), vec2(p.x,p.y)), 0.0)*vec2(k.x, k.y);
//    vec2 d = vec2(length(vec2(p.x,p.y)-vec2(clamp(p.x,-k.z*h.x,k.z*h.x), h.x))*sign(p.y-h.x),p.z-h.y );
//    return min(max(d.x,d.y),0.0) + length(max(d,0.0));
//}

float cuboid( vec3 p, vec3 b )
{
    vec3 q = abs(p) - b;
    return length(max(q,0.0)) + min(max(q.x,max(q.y,q.z)),0.0);
}

float roundBox( vec3 p, vec3 b, float r )
{
    vec3 q = abs(p) - b;
    return length(max(q,0.0)) + min(max(q.x,max(q.y,q.z)),0.0) - r;
}

float boxFrame( vec3 p, vec3 b, float e )
{
    p = abs(p) - b;
    vec3 q = abs(p+e)-e;
    return min(min(
                       length(max(vec3(p.x,q.y,q.z),0.0))+min(max(p.x,max(q.y,q.z)),0.0),
                       length(max(vec3(q.x,p.y,q.z),0.0))+min(max(q.x,max(p.y,q.z)),0.0)),
               length(max(vec3(q.x,q.y,p.z),0.0))+min(max(q.x,max(q.y,p.z)),0.0));
}

float octahedron( vec3 p, float s)
{
    p = abs(p);
    return (p.x+p.y+p.z-s)*0.57735027;
}

float rhombus( vec3 p, float la, float lb, float h, float ra )
{
    p = abs(p);
    vec2 b = vec2(la,lb);
    float f = clamp( (ndot(b,b-2.0*vec2(p.x,p.z)))/dot(b,b), -1.0, 1.0 );
    vec2 q = vec2(length(vec2(p.x,p.z)-0.5*b*vec2(1.0-f,1.0+f))*sign(p.x*b.y+p.z*b.x-b.x*b.y)-ra, p.y-h);
    return min(max(q.x,q.y),0.0) + length(max(q,0.0));
}
//    float octahedron( vec3 p, float s )
//    {
//        p = abs(p);
//        float m = p.x+p.y+p.z-s;
//        vec3 q;
//        if( 3.0*p.x < m ) q = p.xyz;
//        else if( 3.0*p.y < m ) q = p.yzx;
//        else if( 3.0*p.z < m ) q = p.zxy;
//        else return m*0.57735027;
//
//        float k = clamp(0.5*(q.z-q.y+s),0.0,s);
//        return length(vec3(q.x,q.y-s+k,q.z-k));
//    }


float sphere( vec3 p, float s )
{
    return length(p)-s;
}

float cutSphere( vec3 p, float r, float h )
{
    // sampling independent computations (only depend on shape)
    float w = sqrt(r*r-h*h);

    // sampling dependant computations
    vec2 q = vec2( length(vec2(p.x,p.z)), p.y );
    float s = max( (h-r)*q.x*q.x+w*w*(h+r-2.0*q.y), h*q.x-w*q.y );
    return (s<0.0) ? length(q)-r :
           (q.x<w) ? h - q.y     :
           length(q-vec2(w,h));
}


float cutHollowSphere( vec3 p, float r, float h, float t )
{
    // sampling independent computations (only depend on shape)
    float w = sqrt(r*r-h*h);

    // sampling dependant computations
    vec2 q = vec2( length(vec2(p.x,p.z)), p.y );
    return ((h*q.x<w*q.y) ? length(q-vec2(w,h)) :
            abs(length(q)-r) ) - t;
}

float deathStar( vec3 p2, float ra, float rb, float d )
{
    // sampling independent computations (only depend on shape)
    float a = (ra*ra - rb*rb + d*d)/(2.0*d);
    float b = sqrt(max(ra*ra-a*a,0.0));

    // sampling dependant computations
    vec2 p = vec2( p2.x, length(vec2(p2.y, p2.z)) );
    if( p.x*b-p.y*a > d*max(b-p.y,0.0) )
        return length(p-vec2(a,b));
    else
        return max( (length(p            )-ra),
                    -(length(p-vec2(d,0.0))-rb));
}

float capsule( vec3 p, vec3 a, vec3 b, float r )
{
    vec3 pa = p - a, ba = b - a;
    float h = clamp( dot(pa,ba)/dot(ba,ba), 0.0, 1.0 );
    return length( pa - ba*h ) - r;
}

float verticalCapsule( vec3 p, float h, float r )
{
    p.y -= clamp( p.y, 0.0, h );
    return length( p ) - r;
}



float solidAngle( vec3 p, vec2 c, float ra )
{
    // c is the sin/cos of the angle
    vec2 q = vec2( length(vec2(p.x,p.z)), p.y );
    float l = length(q) - ra;
    float m = length(q - c*clamp(dot(q,c),0.0,ra) );
    return max(l,m*sign(c.y*q.x-c.x*q.y));
}

float ellipsoid( vec3 p, vec3 r )
{
    float k0 = length(p/r);
    float k1 = length(p/(r*r));
    return k0*(k0-1.0)/k1;
}

float infiniteCylinder( vec3 p, vec3 c ) //NOTE: this has infinite length
{
    return length(vec2(p.x,p.z)-vec2(c.x,c.y))-c.z;
}

float cylinder( vec3 p, vec3 a, vec3 b, float r ) //arbitrary
{
    vec3  ba = b - a;
    vec3  pa = p - a;
    float baba = dot(ba,ba);
    float paba = dot(pa,ba);
    float x = length(pa*baba-ba*paba) - r*baba;
    float y = abs(paba-baba*0.5)-baba*0.5;
    float x2 = x*x;
    float y2 = y*y*baba;
    float d = (max(x,y)<0.0)?-min(x2,y2):(((x>0.0)?x2:0.0)+((y>0.0)?y2:0.0));
    return sign(d)*sqrt(abs(d))/baba;
}

float roundedCylinder( vec3 p, float ra, float rb, float h )
{
    vec2 d = vec2( length(vec2(p.x,p.z))-2.0*ra+rb, abs(p.y) - h );
    return min(max(d.x,d.y),0.0) + length(max(d,0.0)) - rb;
}

float vesicaSegment(vec3 p,vec3 a,vec3 b,float w )
{
    vec3  c = (a+b)*0.5;
    float l = length(b-a);
    vec3  v = (b-a)/l;
    float y = dot(p-c,v);
    vec2  q = vec2(length(p-c-y*v),abs(y));

    float r = 0.5*l;
    float d = 0.5*(r*r-w*w)/w;
    vec3  h = (r*q.x<d*(q.y-r)) ? vec3(0.0,r,0.0) : vec3(-d,0.0,d+w);

    return length(q-vec2(h.x,h.y)) - h.z;
}

float cone( vec3 p, vec2 q )
{
    // c is the sin/cos of the angle, h is height
    // Alternatively pass q instead of (c,h),
    // which is the point at the base2D
    //vec2 q = h*vec2(c.x/c.y,-1.0);

    vec2 w = vec2( length(vec2(p.x,p.z)), p.y );
    vec2 a = w - q*clamp( dot(w,q)/dot(q,q), 0.0, 1.0 );
    vec2 b = w - q*vec2( clamp( w.x/q.x, 0.0, 1.0 ), 1.0 );
    float k = sign( q.y );
    float d = min(dot( a, a ),dot(b, b));
    float s = max( k*(w.x*q.y-w.y*q.x),k*(w.y-q.y)  );
    return sqrt(d)*sign(s);
}

float roundCone( vec3 p, float r1, float r2, float h )
{
    // sampling independent computations (only depend on shape)
    float b = (r1-r2)/h;
    float a = sqrt(1.0-b*b);

    // sampling dependant computations
    vec2 q = vec2( length(vec2(p.x,p.z)), p.y );
    float k = dot(q,vec2(-b,a));
    if( k<0.0 ) return length(q) - r1;
    if( k>a*h ) return length(q-vec2(0.0,h)) - r2;
    return dot(q, vec2(a,b) ) - r1;
}

float cappedCone( vec3 p, float h, float r1, float r2 )
{
    vec2 q = vec2( length(vec2(p.x,p.z)), p.y );
    vec2 k1 = vec2(r2,h);
    vec2 k2 = vec2(r2-r1,2.0*h);
    vec2 ca = vec2(q.x-min(q.x,(q.y<0.0)?r1:r2), abs(q.y)-h);
    vec2 cb = q - k1 + k2*clamp( dot(k1-q,k2)/dot(k2, k2), 0.0, 1.0 );
    float s = (cb.x<0.0 && ca.y<0.0) ? -1.0 : 1.0;
    return s*sqrt( min(dot(ca, ca),dot(cb, cb)) );
}

float torus( vec3 p, vec2 t )
{
    vec2 q = vec2(length(vec2(p.x,p.y))-t.x,p.z);
    return length(q)-t.y;
}

float cappedTorus( vec3 p, vec2 sc, float ra, float rb)
{
    p.x = abs(p.x);
    float k = (sc.y*p.x>sc.x*p.y) ? dot(vec2(p.x,p.y),sc) : length(vec2(p.x,p.y));
    return sqrt( dot(p,p) + ra*ra - 2.0*ra*k ) - rb;
}

float link( vec3 p, float le, float r1, float r2 )
{
    vec3 q = vec3( p.x, max(abs(p.y)-le,0.0), p.z );
    return length(vec2(length(vec2(q.x,q.y))-r1,q.z)) - r2;
}

float gyroid( vec3 p, float a)
{
	p = p / a;
    return a * ( sin(p.x)*cos(p.y) + sin(p.y)*cos(p.z) + sin(p.z)*cos(p.x) );
}

float neovius( vec3 p, float a)
{
	p = p / a;
    return a * ( cos(p.y) + cos(p.z) + cos(p.x) + 4.0 * cos(p.x)*cos(p.y)*cos(p.z) );
}

float lidinoid( vec3 p, float a)
{
	p = p / a;
    return a * ( sin(p.x)*cos(p.y) + sin(p.y)*cos(p.z) + sin(p.z)*cos(p.x)  + sin(p.x)*sin(p.y)*sin(p.z) );
}

float schwarz_primitive( vec3 p, float a)
{
	p = p / a;
    return a * ( cos(p.y) + cos(p.z) + cos(p.x) );
}

float schwarz_diamond( vec3 p, float a)
{
	p = p / a;
    return a * ( sin(p.x)*sin(p.y)*sin(p.z) + sin(p.x)*cos(p.y)*cos(p.z) + cos(p.x)*sin(p.y)*cos(p.z) + cos(p.x)*cos(p.y)*sin(p.z) );
}

float fischer_koch( vec3 p, float a)
{
	p = p / a;
    return a * ( sin(2.0*p.x)*cos(p.y)*cos(p.z) + sin(2.0*p.y)*cos(p.z)*cos(p.x) + sin(2.0*p.z)*cos(p.x)*cos(p.y) );
}

float fischer( vec3 p, float a, float tau)
{
	p = p / a;
    return a * ( cos(2.0*p.x) + cos(2.0*p.y) + cos(2.0*p.z) - tau*cos(p.x)*cos(p.y)*cos(p.z) );
}

float split_p( vec3 p, float a, float mu)
{
	p = p / a;
    return a * ( cos(p.x) + cos(p.y) + cos(p.z) + mu * (cos(p.x)*cos(p.y) + cos(p.y)*cos(p.z) + cos(p.z)*cos(p.x) ) );
}
/*
float lattice_p( vec3 p, vec3 m)
{
	p = p / a;
    return a * ( sin(m.x*p.x)*cos(m.y*p.y) + sin(m.y*p.y)*cos(m.z*p.z) + sin(m.z*p.z)*cos(m.x*p.x) );
}
*/


float sdf3d(uint kind, vec3 pos, vec3 p1, vec3 p2, vec3 p3, vec3 p4)
{
    switch (kind)
    {
        //quasi-2D primitives
        case PLANE3 :            return plane(pos, p1, p2.r);
        case TRI3 :              return triangle(pos, p1, p2, p3);
        case QUAD4 :             return quad(pos, p1, p2, p3, p4);

        //typical 3D primitives
        //planar
        case CUBOID2 :           return cuboid(pos, p1);
        case CUBOID_ROUNDED3 :   return roundBox(pos, p1, p2.r);
        case CUBOID_FRAME3 :     return boxFrame(pos, p1, p2.r);
        //case TRI_PRISM2 :      return triPrism(pos, p1.xy);
        case OCTAHEDRON2 :       return octahedron(pos, p1.r);
        case RHOMBUS5 :          return rhombus(pos, p1.x, p1.y, p1.z, p2.x);
        //spherical
        case SPHERE2 :           return sphere(pos, p1.r);
        case SPHERE_CUT3 :       return cutSphere(pos, p1.r, p1.g);
        case SPHERE_CUT_HOLLOW4: return cutHollowSphere(pos, p1.r, p1.g, p1.b);//bowl shape
        case DEATH_STAR4 :       return deathStar(pos, p1.r, p1.g, p1.b);
        case VESICA_SEGMENT4 :   return vesicaSegment(pos, p1, p2, p3.r);//sort out params
        case ELLIPSOID3 :        return ellipsoid(pos, p1);
        //cylindrical
        case CYLINDER3 :         return cylinder(pos, p1, p2, p3.r);
        case CYLINDER_INFINITE3 :  return infiniteCylinder(pos, p1);
        case CYLINDER_ROUNDED3 : return roundedCylinder(pos, p1.r, p1.y, p1.z);
        case VERTICAL_CAPSULE3 : return verticalCapsule(pos, p1.x, p1.y);//simple capsule
        case CAPSULE4 :          return capsule(pos, p1, p2, p3.r);//tapered capsule
        //conical
        case CONE3 :             return cone(pos, vec2(p1.x, p1.y));
        case CONE_CAPPED4 :      return cappedCone(pos, p1.z, p1.y, p1.r);
        case CONE_ROUND4 :       return roundCone(pos, p1.y, p1.r, p1.z);
        case SOLID_ANGLE3 :      return solidAngle(pos, vec2(p1.y, p1.z), p1.x);//just the cap?
        //toroidal
        case TORUS3 :            return torus(pos, vec2(p1.x, p1.y));
        case TORUS_CAPPED4 :     return cappedTorus(pos, vec2(p1.x, p1.y), p1.z, p2.x);//sort out params
        case TORUS_LINK4 :       return link(pos, p1.x, p1.y, p1.b);
        //periodic
        case GYROID2 :           return gyroid(pos, p1.r);
        case NEOVIUS1 :          return neovius(pos, p1.x);
        case LIDINOID1 :         return lidinoid(pos, p1.x);
        case SCHWARZ_PRIMITIVE1: return schwarz_primitive(pos, p1.x);
        case SCHWARZ_DIAMOND1 :  return schwarz_diamond(pos, p1.x);
        case FISCHER_KOCH2 :     return fischer_koch(pos, p1.x);
        case FISCHER2 :          return fischer(pos, p1.x, p1.y);
        case SPLIT_P2 :          return split_p(pos, p1.x, p1.y);
        default :               return 0.;
        //...
    }

}vec4 colorize(int ctype,
          float val,
          float refMin,
          float refMax,
          bool clampValues)
{
    if (isnan(val))
    {
        return vec4(0.0,0.0,0.0,1.0);
    }
    if (isinf(val))
    {
        return vec4(1.0,1.0,1.0,1.0);
    }
    if (refMin == refMax)
    {
        return vec4(0.0,0.0,0.0,1.0);
    }
    if (refMin < refMax)
    {
        if (clampValues)
        {
            val = max(min(val, refMax), refMin);
        }

        if (val < refMin || val > refMax)
        {
            return vec4(0.0,0.0,0.0,0.0);
        }
    }
    else if (refMin > refMax)
    {
        if (clampValues)
        {
            val = max(min(val,refMin),refMax);
        }

        if (val < refMax || val > refMin)
        {
            return vec4(0.0,0.0,0.0,0.0);
        }
    }

    float v = (val - refMin) / (refMax - refMin);

    float r = 0.0;
    float g = 0.0;
    float b = 0.0;
    float a = 1.0;
    switch (ctype)
    {
        case 0 : //ColorMap::JET :
        {
            r = min(max(1.5 - abs(v - 0.75) * 4.0, 0.0), 1.0);
            g = min(max(1.5 - abs(v - 0.50) * 4.0, 0.0), 1.0);
            b = min(max(1.5 - abs(v - 0.25) * 4.0, 0.0), 1.0);
            a = 1.0;
            break;
        }
        
        case 1 : //ColorMap::HSV :
        {
            r = v > 0.5 ?  min(max(2.0 - abs(v - 1.0) * 6.0, 0.0), 1.0) : min(max(2.0 - abs(v - 0.0) * 6.0, 0.0), 1.0);
            g = min(max(2.0 - abs(v - 1.0/3.0) * 6.0, 0.0), 1.0);
            b = min(max(2.0 - abs(v - 2.0/3.0) * 6.0, 0.0), 1.0);
            a = 1.0;
            break;
        }

        case 2 : //ColorMap::THERM :
        {
            r = min(v * 3.0, 1.0);
            g = max(min((v - 1.0 / 3.0) * 3.0, 1.0), 0.0);
            b = max((v - 2.0 / 3.0) * 3.0, 0.0);
            a = 1.0;
            break;
        }
        default:// 4...ColorMap::GREY :
        {
            r = v;
            g = v;
            b = v;
            a = 1.0;
            break;
        }
    }
    return vec4(r, g, b, a);
}
//Xplicit Computing's implicit shape renderer
//
//The scene is a flattened expression tree of SDF primitives and operators,
//assembled on the CPU (common/sdf_tree.hpp) and uploaded as uniform arrays.
//Nodes are in post-order (root last); sdf() evaluates them top-down with an
//explicit stack, because transform nodes remap position before descending.

//Node capacity is injected at compile time from the driver's GL_MAX_UNIFORM_BLOCK_SIZE
//(see gpu_implicit_render_test_3d.cpp); this default fits the guaranteed 16 KiB minimum
//block of a conformant GL 4.1 core driver (204 nodes at 80 bytes/node).
#ifndef MAX_NODES
#define MAX_NODES 204u
#endif
const uint PARAMS_PER_NODE = 4u;            //each node carries up to four vec3 parameters
const uint UNARY_BASE = 130u;               //first unary operator code (INVERT, see sdfops.h)
const uint BINARY_BASE = 160u;              //first binary operator code (UNION, see sdfops.h)

//The flattened program lives in a uniform buffer object (std140). This decouples node
//capacity from gl_MaxFragmentUniformVectors and bounds it by GL_MAX_UNIFORM_BLOCK_SIZE
//instead. Layout is 80 bytes/node:
//  uvec4 nodes[MAX_NODES]    @ 0             x:op y:left z:right w:k (bitcast float)
//  vec3  params[4*MAX_NODES] @ 16*MAX_NODES  std140: a vec3 occupies 16 bytes
//No `binding = N` qualifier here on purpose: it is not available until GL 4.3, and this
//renderer targets a GL 4.1 baseline. The binding point is assigned at runtime instead, via
//glUniformBlockBinding(program, index, 0) in gpu_implicit_render_test_3d.cpp (core since 3.1).
layout(std140) uniform NodeBlock {
    uvec4 nodes[MAX_NODES];
    vec3  params[PARAMS_PER_NODE * MAX_NODES];
};

uniform uint node_count;                    //number of live nodes (<= MAX_NODES)
uniform ivec2 resolution;
uniform uint background;                    //0 = none (solid, no field eval); else colorizing mode
uniform float time;
uniform mat4 VP;
uniform mat4 invMVP;
uniform uint maxIterations;                 //raymarch step cap (quality preset)
uniform float epsilon;                      //surface-hit threshold / gradient offset
uniform float clipDepth;                    //screen-space z of the background plane (typically [-1,1])
const float CFL = 0.5;
const vec3 LightSource = vec3(0.0,1.0,0.0);
const float Diffusion = 0.05;
const float Specular = .25;
const float Shading = .5;
const float BACKGROUND_FREQUENCY = 300.0;

layout(location = 0) out vec4 outColor;

float RMS(vec3 vec){return sqrt(dot(vec, vec));}

vec3 Normalize(vec3 vec){return vec / RMS(vec);}

float illumination(vec3 nv)
{
    return max(Diffusion, (.5 + Shading * dot(nv, LightSource)));
}


float shine(vec3 nv)
{
    vec3 reflection = LightSource - 2.*dot(LightSource, nv) * nv;//global space
    reflection = (VP * vec4(reflection,0)).xyz;//screen space
    reflection /= length(reflection);//normalize to [0,1]
    return Specular * max(0.f,  dot(vec3(0.0,0.0,1.0), reflection) );//screen space
}

//compute the signed-distance function at a particular position.
//Top-down evaluation with an explicit stack: position flows DOWN (transforms
//remap it before descending), distance flows UP. The flat program stays
//post-order (root last); only its consumer changed, because transform nodes
//(136-139) cannot be evaluated from child distances alone. No recursion is
//used, so this compiles under GLSL ES 3.00 as well as desktop GL 4.1.
//Frame stages: 0 = first visit (descend), 1 = left/only child done,
//2 = right child done (binary only). `result` always holds the most recently
//completed subtree's distance when a frame resumes.
float sdf(vec3 pos)
{
    if (node_count == 0u) return 1e30;//empty scene: everything is outside
    uint stackIdx[MAX_NODES];
    vec3 stackPos[MAX_NODES];
    uint stackStage[MAX_NODES];
    float stackLeft[MAX_NODES];
    int sp = 0;
    stackIdx[0] = node_count - 1u;   //root is last in post-order
    stackPos[0] = pos;
    stackStage[0] = 0u;
    sp = 1;
    float result = 0.0;
    while (sp > 0)
    {
        int fi = sp - 1;
        uint idx = stackIdx[fi];
        uvec4 n = nodes[idx];
        uint op = n.x;
        float k = uintBitsToFloat(n.w);
        uint stage = stackStage[fi];
        if (stage == 0u)
        {
            if (op < UNARY_BASE) //primitive leaf
            {
                result = sdf3d(op, stackPos[fi], params[PARAMS_PER_NODE*idx], params[PARAMS_PER_NODE*idx+1u], params[PARAMS_PER_NODE*idx+2u], params[PARAMS_PER_NODE*idx+3u]);
                --sp;
            }
            else if (op >= 136u && op <= 139u) //transform: remap position, descend
            {
                vec3 p = stackPos[fi];
                uint base = PARAMS_PER_NODE * idx;
                if (op == 136u)      //TRANSLATE
                    p = sdfTranslate(p, params[base]);
                else if (op == 137u) //ROTATE: axis=params[0], angle=params[1].x, pivot=params[1].yz + params[2].x
                    p = sdfRotateAxisAngle(p, params[base], params[base+1u].x,
                                           vec3(params[base+1u].y, params[base+1u].z, params[base+2u].x));
                else if (op == 138u) //SCALE
                    p = sdfScalePoint(p, params[base]);
                else                 //TRANSFORM: t=params[0], quat=params[1].xyz + params[2].x, s=params[2].yz + params[3].x
                    p = sdfTransformPoint(p, params[base], vec4(params[base+1u], params[base+2u].x), vec3(params[base+2u].yz, params[base+3u].x));
                stackStage[fi] = 1u;
                stackIdx[sp] = n.y; stackPos[sp] = p; stackStage[sp] = 0u; ++sp;
            }
            else if (op < BINARY_BASE) //scalar unary operator: descend, combine on return
            {
                stackStage[fi] = 1u;
                stackIdx[sp] = n.y; stackPos[sp] = stackPos[fi]; stackStage[sp] = 0u; ++sp;
            }
            else //binary operator: descend into the left child first
            {
                stackStage[fi] = 1u;
                stackIdx[sp] = n.y; stackPos[sp] = stackPos[fi]; stackStage[sp] = 0u; ++sp;
            }
        }
        else if (stage == 1u)
        {
            if (op >= 136u && op <= 139u) //transform: apply distance correction on the way up
            {
                uint base = PARAMS_PER_NODE * idx;
                if (op == 138u)      //SCALE: conservative min|s_i| correction
                    result *= sdfScaleCorrection(params[base]);
                else if (op == 139u) //TRANSFORM: same, from its scale components
                    result *= sdfScaleCorrection(vec3(params[base+2u].yz, params[base+3u].x));
                --sp; //TRANSLATE / ROTATE are rigid: distance unchanged
            }
            else if (op < BINARY_BASE) //scalar unary operator
            {
                result = unary_operator(op, result, k);
                --sp;
            }
            else //binary operator: stash left result, descend into the right child
            {
                stackLeft[fi] = result;
                stackStage[fi] = 2u;
                stackIdx[sp] = n.z; stackPos[sp] = stackPos[fi]; stackStage[sp] = 0u; ++sp;
            }
        }
        else //stage == 2u: binary operator, both children done
        {
            result = binary_operator(op, stackLeft[fi], result, k);
            --sp;
        }
    }
    return result;
}

//tetrahedral gradient of the analytic sdf: 4 evaluations instead of the
//6 a central difference needs (iq's tetrahedron trick)
vec3 sdf_gradient(vec3 pos)
{
    const vec3 v1 = vec3( 1.0, -1.0, -1.0);
    const vec3 v2 = vec3(-1.0, -1.0,  1.0);
    const vec3 v3 = vec3(-1.0,  1.0, -1.0);
    const vec3 v4 = vec3( 1.0,  1.0,  1.0);
    return v1*sdf(pos + epsilon*v1) + v2*sdf(pos + epsilon*v2)
         + v3*sdf(pos + epsilon*v3) + v4*sdf(pos + epsilon*v4);
}




//paint the background: a planar evaluation of the SDF at clipDepth (a
//clipping plane in screen space). Mode 0 ("none") is solid black and skips
//the field evaluation entirely -- the fast default.
vec3 paint_background(vec3 ray_pos)
{
    if (background == 0u) return vec3(0.0);
    ray_pos.z = clipDepth;
    switch(background)
    {
        case 1u : // white
        {
            return vec3(1.0);
        }
        case 2u : // grey
        {
            return vec3(.5);
        }
        case 3u : // red
        {
            return vec3(1.0,0.0,0.0);
        }
        case 4u : // green
        {
            return vec3(0.0,1.0,0.0);
        }
        case 5u : // blue
        {
            return vec3(0.0,0.0,1.0);
        }
        case 6u : // RGB soft cross-hatch
        {
            return 0.2 + vec3(0.2*sin(BACKGROUND_FREQUENCY*ray_pos.x), 0.2*cos(BACKGROUND_FREQUENCY*ray_pos.y), 0);
        }
        case 7u : // soft checker board
        {
            float b = 1.0 + sin(BACKGROUND_FREQUENCY*ray_pos.x)*cos(BACKGROUND_FREQUENCY*ray_pos.y);
            return vec3(b);
        }
        case 8u : // checker board
        {
            float b = 1.0 + sin(BACKGROUND_FREQUENCY*ray_pos.x)*cos(BACKGROUND_FREQUENCY*ray_pos.y);
            b *= b*b*b*b*b;
            return vec3(b);
        }
        case 9u : //SDF RGB isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            float c = cos(BACKGROUND_FREQUENCY*d);
            return vec3(b*b, c*c, b*c);//ripple effect
        }
        case 10u : //SDF RGB isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            float c = cos(BACKGROUND_FREQUENCY*d);
            return vec3(b*c, b*b, c*c);//ripple effect
        }
        case 11u : //SDF zebra isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            return vec3(b, b, b);//ripple effect
        }
        case 12u : //SDF red isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            return vec3(b, 0, 0);//ripple effect
        }
        case 13u : //SDF green isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            return vec3(0.0, b, 0);//ripple effect
        }
        case 14u : //SDF blue isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = sin(BACKGROUND_FREQUENCY*d);
            return vec3(0.0, 0.0, b);//ripple effect
        }

        case 15u : //SDF scalar field JET
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            return colorize(0,d,-.5,.5,true).rgb;
        }
        case 16u : //SDF scalar field HSV
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            return colorize(1,d,-.5,.5,true).rgb;
        }
        case 17u : //SDF scalar field THERM
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            return colorize(2,d,.5,-.5,true).rgb;//flip scale
        }
        case 18u : //SDF scalar field GREY
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            return colorize(3,d,.5,-.5,true).rgb;//flip scale
        }
        case 19u : //SDF jet isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = .5 + .5*sin(BACKGROUND_FREQUENCY*d);
            return b * colorize(0,d,-.5,.5,true).rgb;
        }
        case 20u : //SDF hsv isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = .5 + .5*sin(BACKGROUND_FREQUENCY*d);
            return b * colorize(1,d,-.5,.5,true).rgb;
        }
        default:
        case 21u : //SDF hot isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = .5 + .5*sin(BACKGROUND_FREQUENCY*d);
            return b * colorize(2,d,.5,-.5,true).rgb;
        }
        case 22u : //SDF grey isocontours
        {
            float d = sdf((invMVP*vec4(ray_pos,1)).xyz);
            float b = .5 + .5*sin(BACKGROUND_FREQUENCY*d);
            return b * colorize(3,d,.5,-.5,true).rgb;
        }

    }
    return vec3(0.0);
}



//March in geometry space along the view ray through pixel uv. Stepping in
//NDC z (the old scheme) only works for orthographic projection: under
//perspective, NDC depth is non-linear, so CFL*d steps overshoot surfaces.
//Here ro/rd come from unprojecting the near/far points of this pixel, and
//the clip plane is tested by re-projecting each sample to NDC.
vec3 march_ray(vec2 uv)
{
    vec4 ro4 = invMVP * vec4(uv, -1.0, 1.0);
    vec4 far4 = invMVP * vec4(uv, 1.0, 1.0);
    vec3 ro = ro4.xyz / ro4.w;
    vec3 rd = normalize(far4.xyz / far4.w - ro);
    float t = 0.0;
    for (uint i=0u; i<maxIterations; i++)
    {
        vec3 pos = ro + t*rd;
        // The clip plane only exists when a background mode is selected.
        // With background == 0 ("none") there is no plane: rays traverse the
        // remainder of the scene and terminate on the travel bound below.
        if (background != 0u)
        {
            vec4 ndc = VP * vec4(pos, 1.0);
            if (ndc.z / ndc.w > clipDepth) return paint_background(vec3(uv, clipDepth));
        }
        float d = sdf(pos);
        if (d < epsilon) //touches boundary: shade with the gradient normal
        {
            vec3 nv = sdf_gradient(pos);
            nv /= length(nv);
            vec3 c = vec3(.5) + .5 * abs(nv); //normal colors in geometric space
            c *= illumination(nv);
            c += shine(nv);
            return c;
        }
        t += CFL*d; //advance shy of the SDF (closest approach)
        if (t > 10.0) break; //travelled past any plausible surface: stop crawling
    }
    return paint_background(vec3(uv, clipDepth));
}





//MAIN
void main(void){
    //established [0,1] coordinate system in pixel space
    vec2 uv = vec2(gl_FragCoord.xy) / vec2(resolution) - vec2(.5, .5);//center is {0,0}
    outColor.rgb = march_ray(uv); //raymarch the view ray through this pixel
}
