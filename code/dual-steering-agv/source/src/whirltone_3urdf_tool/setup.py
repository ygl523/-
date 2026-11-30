from setuptools import setup
from glob import glob

package_name = 'whirltone_3urdf_tool'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name, glob('launch/*.py')),
  	('share/' + package_name+'/urdf/', glob('urdf/*')),
  	('share/' + package_name+'/rviz/', glob('rviz/*')),
  	('share/' + package_name+'/meshes/collision/', glob('meshes/collision/*')),
  	('share/' + package_name+'/meshes/visual/', glob('meshes/visual/*')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='ros-industrial',
    maintainer_email='TODO:',
    description='TODO: Package description',
    license='TODO: License declaration',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'odom_publisher = whirltone_3urdf_tool.odom_publisher:main',
            'agv_odometry_node = whirltone_3urdf_tool.agv_odometry_node:main',
            'scan_filter_node = whirltone_3urdf_tool.scan_filter_node:main',
            'imu_cov_republisher = whirltone_3urdf_tool.imu_cov_republisher:main',
        ],
    },
)
