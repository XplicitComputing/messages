#version 300 es
precision highp float;
layout (location = 0) in vec3 positions;


void main(void)
{
	gl_Position = vec4(positions, 1.f);
}
