
from setuptools import setup

package_name = 'mrr1_can_driver'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    data_files=[
        (
            'share/ament_index/resource_index/packages',
            ['resource/' + package_name]
        ),
        (
            'share/' + package_name,
            ['package.xml']
        ),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='radar_driver',
    maintainer_email='user@example.com',
    description='Aptiv MRR1 CAN receiver',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'can_rx = mrr1_can_driver.can_rx_node:main',
            'visualize = mrr1_can_driver.visualization_node:main',
        ],
    },
)

