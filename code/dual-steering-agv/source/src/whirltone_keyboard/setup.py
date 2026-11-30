from setuptools import find_packages, setup

package_name = 'whirltone_keyboard'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='wheeltec',
    maintainer_email='wheeltec@todo.todo',
    description='TODO: Package description',
    license='TODO: License declaration',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'teleop_keyboard = whirltone_keyboard.teleop_keyboard:main',
            'sdo_read_node = whirltone_keyboard.sdo_read_node:main',
            'see_sdo_node = whirltone_keyboard.see_sdo_node:main',
            'cmd_vel_to_canopen = whirltone_keyboard.cmd_vel_to_canopen:main',
            'cmd_vel_to_canopen_xieyi = whirltone_keyboard.cmd_vel_to_canopen_xieyi:main',
        ],
    },
)
