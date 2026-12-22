{
    "name": "Training eLearning LTI",
    "version": "20.0.1.1.0",
    "summary": "Optional LTI 1.3 external learning activities and platform keys",
    "category": "Website/eLearning",
    "author": "Training Management contributors",
    "website": "https://github.com/Progideo/training_management_elearning",
    "license": "LGPL-3",
    "depends": ["training_elearning"],
    "external_dependencies": {"python": [
        "packaging", "lti1p3platform==0.1.8+neopro.1.gd2df1f6", "PyJWT>=2.10.1,<3",
        "jwcrypto>=1.5.6,<2", "cryptography", "typing_extensions>=4.8", "requests",
    ]},
    "data": ["security/groups.xml", "security/ir.access.csv", "views/config.xml", "views/activity.xml"],
    "installable": True,
    "auto_install": False,
}
