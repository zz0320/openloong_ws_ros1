#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from distutils.core import setup
from catkin_pkg.python_setup import generate_distutils_setup

setup_args = generate_distutils_setup(
    packages=['sampler_rosbag', 'sampler_rosbag.core', 'sampler_rosbag.transport', 
              'sampler_rosbag.business', 'sampler_rosbag.utils'],
    package_dir={'': 'src'}
)

setup(**setup_args)

